"""
Automated End-to-End API, Authorization & Workflow Tests for AccessPulse.
Runs against a fresh temporary SQLite database and an ephemeral HTTP server port.
"""
import http.cookiejar
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import app_server
import db


class ApiClient:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))


class AccessPulseTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp_dir.name, "test_accesspulse.db")
        app_server.init_app_db(cls.db_path)

        class TestHandler(app_server.AccessPulseHandler):
            db_path = cls.db_path
            def log_message(self, format, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp_dir.cleanup()

    def test_01_public_places_and_three_states(self):
        visitor = ApiClient(self.base_url)
        status, data = visitor.request("GET", "/api/places")
        self.assertEqual(status, 200)
        colors = {p["id"]: p["summary"]["color"] for p in data["places"]}
        self.assertEqual(colors["place-metro-mg"], "RED")
        self.assertEqual(colors["place-hospital-bowring"], "YELLOW")
        self.assertEqual(colors["place-govt-vidhana"], "GREEN")

    def test_02_submit_report_and_recalculate_marker(self):
        maya = ApiClient(self.base_url)
        s, _ = maya.request("POST", "/api/auth/login", {"email": "maya.demo@accesspulse.example", "password": "DemoPass123!"})
        self.assertEqual(s, 200)

        # Invalid submission fails validation
        s, _ = maya.request("POST", "/api/complaints", {"placeId": "place-govt-vidhana", "category": "RAMP_BLOCKED", "title": "abc", "description": "short"})
        self.assertEqual(s, 400)

        # Valid submission turns GREEN place -> YELLOW (unverified)
        s, created = maya.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-govt-vidhana",
                "category": "RAMP_BLOCKED",
                "title": "West Gate ramp blocked by barricades",
                "description": "Metal barricades are placed across the bottom of the West Gate wheelchair ramp.",
            },
        )
        self.assertEqual(s, 201)
        cid = created["complaint"]["id"]

        _, place_res = maya.request("GET", "/api/places/place-govt-vidhana")
        self.assertEqual(place_res["place"]["summary"]["color"], "YELLOW")

        # Duplicate confirmation by same reporter is rejected (409)
        s, _ = maya.request("POST", f"/api/complaints/{cid}/verify", {"action": "CONFIRM"})
        self.assertEqual(s, 409)

        # Second user (Arjun, who is an owner elsewhere!) can confirm as a visitor -> YELLOW becomes RED
        arjun = ApiClient(self.base_url)
        s, _ = arjun.request("POST", "/api/auth/login", {"email": "arjun.demo@accesspulse.example", "password": "DemoPass123!"})
        self.assertEqual(s, 200)
        s, _ = arjun.request("POST", f"/api/complaints/{cid}/verify", {"action": "CONFIRM"})
        self.assertEqual(s, 200)

        _, place_res2 = arjun.request("GET", "/api/places/place-govt-vidhana")
        self.assertEqual(place_res2["place"]["summary"]["color"], "RED")

        # Arjun cannot edit Maya's complaint (403)
        s, _ = arjun.request("PATCH", f"/api/complaints/{cid}", {"action": "EDIT", "title": "Hacked", "description": "Trying to edit another user report"})
        self.assertEqual(s, 403)

    def test_03_owner_place_scoping_and_admin_approval(self):
        maya = ApiClient(self.base_url)
        maya.request("POST", "/api/auth/login", {"email": "maya.demo@accesspulse.example", "password": "DemoPass123!"})

        # Unapproved user cannot access owner dashboard (403)
        s, _ = maya.request("GET", "/api/owner/dashboard")
        self.assertEqual(s, 403)

        # Arjun owns place-metro-mg & place-hospital-bowring, NOT place-library-central (rep-104)
        arjun = ApiClient(self.base_url)
        arjun.request("POST", "/api/auth/login", {"email": "arjun.demo@accesspulse.example", "password": "DemoPass123!"})
        s, owner_dash = arjun.request("GET", "/api/owner/dashboard")
        self.assertEqual(s, 200)
        owned_ids = {p["id"] for p in owner_dash["ownedPlaces"]}
        self.assertEqual(owned_ids, {"place-metro-mg", "place-hospital-bowring"})

        # Arjun cannot respond to State Central Library's complaint rep-104 by changing ID (403)
        s, _ = arjun.request(
            "POST",
            "/api/owner/complaints/rep-104/respond",
            {"status": "OWNER_ACKNOWLEDGED", "responseText": "Unauthorized cross-place attempt"},
        )
        self.assertEqual(s, 403)

        # Arjun CAN respond to his own place's complaint rep-101
        s, resp_data = arjun.request(
            "POST",
            "/api/owner/complaints/rep-101/respond",
            {"status": "RESOLUTION_SUBMITTED", "responseText": "Lift technician completed repair; awaiting confirmation."},
        )
        self.assertEqual(s, 200)
        self.assertEqual(resp_data["complaint"]["status"], "RESOLUTION_SUBMITTED")

        # Arjun can request moderation (creates auditable record, does NOT delete complaint)
        s, mod_res = arjun.request(
            "POST",
            "/api/owner/complaints/rep-103/moderation-request",
            {"reason": "Delivery vans already moved; checking duplicate."},
        )
        self.assertEqual(s, 201)

        # Non-admin cannot access admin dashboard (403)
        s, _ = arjun.request("GET", "/api/admin/dashboard")
        self.assertEqual(s, 403)

        # Admin can approve Maya's pending claim own-4 and review moderation request
        admin = ApiClient(self.base_url)
        s, _ = admin.request("POST", "/api/auth/login", {"email": "admin.demo@accesspulse.example", "password": "AdminPass123!"})
        self.assertEqual(s, 200)
        s, admin_dash = admin.request("GET", "/api/admin/dashboard")
        self.assertEqual(s, 200)
        self.assertGreaterEqual(admin_dash["counts"]["pendingClaims"], 1)

        s, _ = admin.request("POST", "/api/admin/claims/own-4/review", {"decision": "APPROVED", "note": "Verified volunteer credentials."})
        self.assertEqual(s, 200)

        # Now Maya has owner access scoped ONLY to place-park-cubbon
        s, maya_owner = maya.request("GET", "/api/owner/dashboard")
        self.assertEqual(s, 200)
        self.assertEqual([p["id"] for p in maya_owner["ownedPlaces"]], ["place-park-cubbon"])

    def test_04_upload_validation_withdraw_analytics_and_admin_controls(self):
        # Register a fresh user
        fresh = ApiClient(self.base_url)
        s, reg = fresh.request(
            "POST",
            "/api/auth/register",
            {"name": "Samira Rao", "email": "samira.test@accesspulse.example", "password": "Password123!"},
        )
        self.assertEqual(s, 201)
        uid = reg["user"]["id"]

        # Invalid image MIME/signature rejected
        s, _ = fresh.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-mall-orion",
                "category": "PARKING_BLOCKED",
                "title": "Basement ramp blocked",
                "description": "Cones placed across accessible parking bay.",
                "photoDataUrl": "data:image/png;base64,notapng",
            },
        )
        self.assertEqual(s, 400)

        # Valid 1x1 PNG accepted and served
        png_1x1 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        s, created = fresh.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-mall-orion",
                "category": "PARKING_BLOCKED",
                "title": "Accessible parking bay obstructed",
                "description": "Delivery pallets stacked inside designated accessible parking bay.",
                "photoDataUrl": png_1x1,
            },
        )
        self.assertEqual(s, 201)
        cid = created["complaint"]["id"]
        photo_url = created["complaint"]["photoUrl"]
        self.assertTrue(photo_url.startswith("/uploads/"))

        # Withdraw own complaint -> removes from active public place count
        s, _ = fresh.request("PATCH", f"/api/complaints/{cid}", {"action": "WITHDRAW"})
        self.assertEqual(s, 200)
        _, mall = fresh.request("GET", "/api/places/place-mall-orion")
        self.assertEqual(mall["place"]["summary"]["color"], "GREEN")

        # Analytics endpoint works
        s, analytics = fresh.request("GET", "/api/analytics")
        self.assertEqual(s, 200)
        self.assertGreaterEqual(analytics["totalComplaints"], 5)

        # Admin creates a new place and suspends fresh user
        admin = ApiClient(self.base_url)
        admin.request("POST", "/api/auth/login", {"email": "admin.demo@accesspulse.example", "password": "AdminPass123!"})
        s, new_place = admin.request(
            "POST",
            "/api/admin/places",
            {
                "name": "Indiranagar Metro Station (Test)",
                "address": "100 Feet Rd, Bengaluru",
                "category": "Metro station",
                "lat": 12.9784,
                "lng": 77.6408,
            },
        )
        self.assertEqual(s, 201)
        s, _ = admin.request("GET", f"/api/places/{new_place['placeId']}")
        self.assertEqual(s, 200)

        s, _ = admin.request("POST", f"/api/admin/users/{uid}/status", {"accountStatus": "SUSPENDED"})
        self.assertEqual(s, 200)
        s, _ = fresh.request("POST", "/api/auth/login", {"email": "samira.test@accesspulse.example", "password": "Password123!"})
        self.assertEqual(s, 403)

    def test_05_verify_queue_reopen_and_freshness_settings(self):
        visitor = ApiClient(self.base_url)
        s, qdata = visitor.request("GET", "/api/verify-queue")
        self.assertEqual(s, 200)
        s_slash, qdata_slash = visitor.request("GET", "/api/verify-queue/")
        self.assertEqual(s_slash, 200)
        self.assertEqual(len(qdata["queue"]), len(qdata_slash["queue"]))
        qids = {item["id"] for item in qdata["queue"]}
        self.assertIn("rep-103", qids)
        self.assertIn("rep-104", qids)
        self.assertIn("rep-106", qids)

        # Verify homepage live statistics come from SQLite analytics
        s_ana, ana = visitor.request("GET", "/api/analytics")
        self.assertEqual(s_ana, 200)
        self.assertGreaterEqual(ana["placesTracked"], 8)
        self.assertGreaterEqual(ana["communityVerifications"], 10)
        self.assertIn("activeReports", ana)
        self.assertIn("resolvedIssues", ana)

        # Verify hero image and HTML serve cleanly
        with urllib.request.urlopen(self.base_url + "/hero-entrance.jpg", timeout=5) as img_resp:
            self.assertEqual(img_resp.status, 200)
            self.assertGreater(len(img_resp.read()), 1000)

        # Reopen a resolved barrier (rep-107 at Cubbon Park East Gate) -> GREEN turns YELLOW
        maya = ApiClient(self.base_url)
        maya.request("POST", "/api/auth/login", {"email": "maya.demo@accesspulse.example", "password": "DemoPass123!"})
        s, _ = maya.request("POST", "/api/complaints/rep-107/verify", {"action": "REOPEN", "note": "Fencing put back up."})
        self.assertEqual(s, 200)
        _, park = maya.request("GET", "/api/places/place-park-cubbon")
        self.assertEqual(park["place"]["summary"]["color"], "YELLOW")

        # Admin updates freshness settings
        admin = ApiClient(self.base_url)
        admin.request("POST", "/api/auth/login", {"email": "admin.demo@accesspulse.example", "password": "AdminPass123!"})
        s, _ = admin.request("POST", "/api/admin/settings", {"halfLifeHours": 4, "reconfirmHours": 3, "expireHours": 24})
        self.assertEqual(s, 200)
        _, cfg = admin.request("GET", "/api/config")
        self.assertEqual(cfg["freshnessHalfLifeHours"], 4.0)
        self.assertEqual(cfg["reconfirmThresholdHours"], 3.0)

    def test_06_confirm_yellow_to_red_after_dispute_reopen_and_stale(self):
        # 1. Stale report rep-104 at State Central Library (YELLOW -> RED when confirmed by 2nd user)
        arjun = ApiClient(self.base_url)
        arjun.request("POST", "/api/auth/login", {"email": "arjun.demo@accesspulse.example", "password": "DemoPass123!"})
        s, _ = arjun.request("POST", "/api/complaints/rep-104/verify", {"action": "CONFIRM"})
        self.assertEqual(s, 200)
        _, lib = arjun.request("GET", "/api/places/place-library-central")
        self.assertEqual(lib["place"]["summary"]["color"], "RED")

        # 2. Disputed report rep-106 at Central College: Priya previously disputed; when Priya confirms, active dispute clears -> RED with Maya+Priya confirms
        priya = ApiClient(self.base_url)
        priya.request("POST", "/api/auth/login", {"email": "priya.demo@accesspulse.example", "password": "DemoPass123!"})
        s, _ = priya.request("POST", "/api/complaints/rep-106/verify", {"action": "CONFIRM"})
        self.assertEqual(s, 200)
        _, college = priya.request("GET", "/api/places/place-college-central")
        self.assertEqual(college["place"]["summary"]["color"], "RED")

        # 3. Clear -> Reopen -> Confirm: old disputes/confirms before CLEAR do not block new cycle from turning RED
        s, _ = priya.request("POST", "/api/complaints/rep-106/verify", {"action": "CLEAR"})
        self.assertEqual(s, 200)
        s, _ = priya.request("POST", "/api/complaints/rep-106/verify", {"action": "REOPEN"})
        self.assertEqual(s, 200)
        _, college_y = priya.request("GET", "/api/places/place-college-central")
        self.assertEqual(college_y["place"]["summary"]["color"], "YELLOW")

        s, _ = arjun.request("POST", "/api/complaints/rep-106/verify", {"action": "CONFIRM"})
        self.assertEqual(s, 200)
        _, college_r = arjun.request("GET", "/api/places/place-college-central")
        self.assertEqual(college_r["place"]["summary"]["color"], "RED")

    def test_07_in_app_notifications_and_backend_duplicate_check(self):
        # Unauthenticated notification read fails with 401
        anon = ApiClient(self.base_url)
        s, _ = anon.request("GET", "/api/notifications")
        self.assertEqual(s, 401)

        # Maya already submitted rep-104 (FOOTPATH_OBSTRUCTED at place-library-central) -> actually created 18h ago, so let's test fresh submission + duplicate check!
        maya = ApiClient(self.base_url)
        maya.request("POST", "/api/auth/login", {"email": "maya.demo@accesspulse.example", "password": "DemoPass123!"})
        s, created = maya.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-metro-mg",
                "category": "RAMP_BLOCKED",
                "title": "Exit A ramp blocked by vendor carts",
                "description": "Three pushcarts are parked across the Exit A wheelchair ramp.",
            },
        )
        self.assertEqual(s, 201)

        # Same user submitting another open report in same (place, category) within 24h is blocked (409)
        s, dup_same = maya.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-metro-mg",
                "category": "RAMP_BLOCKED",
                "title": "Exit A ramp still blocked",
                "description": "Pushcarts blocking Exit A ramp.",
            },
        )
        self.assertEqual(s, 409)
        self.assertTrue(dup_same["existingComplaint"]["sameReporter"])

        # Different user (Priya) submitting a very similar report is flagged 409 unless allowDistinct=True
        priya = ApiClient(self.base_url)
        priya.request("POST", "/api/auth/login", {"email": "priya.demo@accesspulse.example", "password": "DemoPass123!"})
        s, dup_cross = priya.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-metro-mg",
                "category": "RAMP_BLOCKED",
                "title": "Exit A ramp blocked by vendor carts",
                "description": "Pushcarts parked across the Exit A ramp entrance.",
            },
        )
        self.assertEqual(s, 409)
        self.assertFalse(dup_cross["existingComplaint"]["sameReporter"])

        # With allowDistinct=True, Priya can submit a genuinely distinct ramp barrier
        s, distinct_res = priya.request(
            "POST",
            "/api/complaints",
            {
                "placeId": "place-metro-mg",
                "category": "RAMP_BLOCKED",
                "title": "Exit C west ramp blocked by road barriers",
                "description": "Road barriers placed on Exit C ramp.",
                "allowDistinct": True,
            },
        )
        self.assertEqual(s, 201)

        # Arjun (owner of place-metro-mg) received notifications for the new reports and can mark them read
        arjun = ApiClient(self.base_url)
        arjun.request("POST", "/api/auth/login", {"email": "arjun.demo@accesspulse.example", "password": "DemoPass123!"})
        s, notif_res = arjun.request("GET", "/api/notifications")
        self.assertEqual(s, 200)
        self.assertGreaterEqual(notif_res["unreadCount"], 2)

        # Arjun responds to Maya's new report -> Maya receives OWNER_RESPONSE notification
        s, _ = arjun.request(
            "POST",
            f"/api/owner/complaints/{created['complaint']['id']}/respond",
            {"status": "OWNER_ACKNOWLEDGED", "responseText": "Security team dispatched to clear Exit A ramp."},
        )
        self.assertEqual(s, 200)

        s, maya_notifs = maya.request("GET", "/api/notifications")
        self.assertEqual(s, 200)
        self.assertTrue(any(n["type"] == "OWNER_RESPONSE" and not n["isRead"] for n in maya_notifs["notifications"]))

        # Mark all read for Maya
        s, _ = maya.request("POST", "/api/notifications/read", {"all": True})
        self.assertEqual(s, 200)
        s, maya_after = maya.request("GET", "/api/notifications")
        self.assertEqual(maya_after["unreadCount"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
