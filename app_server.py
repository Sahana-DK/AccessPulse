"""
AccessPulse — Threaded Python HTTP Server + REST API + SQLite Persistence
Zero external dependencies required (Python 3.10+ standard library).
"""
import base64
import difflib
import json
import mimetypes
import os
import secrets
import signal
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import db

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOADS_DIR = os.environ.get("AP_UPLOADS_DIR", os.path.join(ROOT_DIR, "uploads"))
os.makedirs(UPLOADS_DIR, exist_ok=True)

SESSION_COOKIE_NAME = "ap_session"
SESSION_TTL_HOURS = 48
MAX_IMAGE_BYTES = 3 * 1024 * 1024  # 3 MB

ALLOWED_OWNER_STAGES = {
    "OWNER_ACKNOWLEDGED": "Acknowledged",
    "INVESTIGATING": "Investigating",
    "RESOLUTION_SUBMITTED": "Resolution Submitted",
}


def init_app_db(db_path: str = db.DB_PATH) -> None:
    conn = db.get_connection(db_path)
    try:
        db.init_schema(conn)
        db.seed_database(conn, force=False)
    finally:
        conn.close()


def save_validated_image(data_url: str | None) -> str | None:
    if not data_url:
        return None
    if not isinstance(data_url, str) or ";base64," not in data_url:
        raise ValueError("Invalid image format.")
    header, b64_part = data_url.split(";base64,", 1)
    mime = header.replace("data:", "").strip().lower()
    ext_map = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
    if mime not in ext_map:
        raise ValueError("Only PNG, JPEG, and WEBP images are permitted.")
    try:
        raw = base64.b64decode(b64_part, validate=True)
    except Exception as exc:
        raise ValueError("Malformed base64 image payload.") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 3 MB maximum limit.")

    # Verify magic bytes
    if mime == "image/png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("File content does not match PNG signature.")
    if mime == "image/jpeg" and not raw.startswith(b"\xff\xd8\xff"):
        raise ValueError("File content does not match JPEG signature.")
    if mime == "image/webp" and not (raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"):
        raise ValueError("File content does not match WEBP signature.")

    filename = f"{secrets.token_hex(16)}{ext_map[mime]}"
    filepath = os.path.join(UPLOADS_DIR, filename)
    with open(filepath, "wb") as f:
        f.write(raw)
    return filename


class AccessPulseHandler(BaseHTTPRequestHandler):
    db_path = db.DB_PATH

    def log_message(self, format, *args):
        # Clean concise server log
        print(f"[AccessPulse] {self.address_string()} - {format % args}")

    def _send_json(self, status: int, payload: dict | list, extra_headers: list[tuple[str, str]] | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > 5 * 1024 * 1024:
            raise ValueError("Request body too large.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid JSON body.") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def _get_session_token(self) -> str | None:
        cookie_header = self.headers.get("Cookie")
        if not cookie_header:
            return None
        c = cookies.SimpleCookie()
        c.load(cookie_header)
        morsel = c.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else None

    def _get_authenticated_user(self, conn) -> dict | None:
        token = self._get_session_token()
        if not token:
            return None
        row = conn.execute(
            """
            SELECT u.user_id, u.name, u.email, u.role, u.account_status, s.expires_at
            FROM sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        exp = datetime.fromisoformat(row["expires_at"])
        if exp < datetime.now(timezone.utc) or row["account_status"] != "ACTIVE":
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            return None

        owned = conn.execute(
            "SELECT place_id FROM place_owners WHERE user_id = ? AND verification_status = 'APPROVED'",
            (row["user_id"],),
        ).fetchall()
        return {
            "id": row["user_id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
            "ownedPlaceIds": [r["place_id"] for r in owned],
        }

    def _create_session_cookie(self, conn, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires = now + timedelta(hours=SESSION_TTL_HOURS)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), expires.isoformat()),
        )
        conn.commit()
        secure_flag = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
        return f"{SESSION_COOKIE_NAME}={token}; HttpOnly; Path=/; SameSite=Lax{secure_flag}"

    def _serve_static(self, rel_path: str) -> None:
        if rel_path == "/":
            rel_path = "/index.html"
        if rel_path.startswith("/uploads/"):
            filename = os.path.basename(rel_path)
            target = os.path.join(UPLOADS_DIR, filename)
            if not target.startswith(UPLOADS_DIR) or not os.path.isfile(target):
                self.send_error(404, "File not found")
                return
        else:
            clean = os.path.normpath(rel_path.lstrip("/"))
            if clean.startswith("..") or clean in ("db.py", "app_server.py", "accesspulse.db"):
                self.send_error(403, "Forbidden")
                return
            target = os.path.join(ROOT_DIR, clean)
            if not target.startswith(ROOT_DIR) or not os.path.isfile(target):
                self.send_error(404, "File not found")
                return

        mime, _ = mimetypes.guess_type(target)
        with open(target, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        if target.endswith((".html", ".js", ".css")):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(data)

    # --------------------------------------------------------
    # HTTP GET
    # --------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        conn = db.get_connection(self.db_path)
        try:
            user = self._get_authenticated_user(conn)

            if path == "/api/health":
                places_count = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
                self._send_json(200, {"ok": True, "database": "sqlite", "places": places_count})
                return

            if path == "/api/config":
                fset = db.get_freshness_settings(conn)
                self._send_json(
                    200,
                    {
                        "freshnessHalfLifeHours": fset["halfLifeHours"],
                        "reconfirmThresholdHours": fset["reconfirmHours"],
                        "expireThresholdHours": fset["expireHours"],
                        "reportCategories": db.REPORT_CATEGORIES,
                        "placeCategories": db.PLACE_CATEGORIES,
                    },
                )
                return

            if path == "/api/verify-queue":
                rows = conn.execute(
                    """
                    SELECT c.*, p.name AS place_name, p.address AS place_address
                    FROM complaints c
                    JOIN places p ON p.place_id = c.place_id
                    WHERE c.is_hidden = 0 AND c.status != 'WITHDRAWN'
                    ORDER BY c.last_updated_at DESC
                    """
                ).fetchall()
                queue = []
                for r in rows:
                    item = db.serialize_complaint(conn, r)
                    if item["effectiveStatus"] in (
                        "NEW_UNVERIFIED",
                        "NEEDS_RECONFIRMATION",
                        "DISPUTED",
                        "RESOLUTION_SUBMITTED",
                    ):
                        item["placeName"] = r["place_name"]
                        item["placeAddress"] = r["place_address"]
                        queue.append(item)
                self._send_json(200, {"queue": queue})
                return

            if path == "/api/analytics":
                fset = db.get_freshness_settings(conn)
                places_tracked = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
                verifications_count = conn.execute("SELECT COUNT(*) FROM verifications").fetchone()[0]
                rows = conn.execute(
                    "SELECT c.*, p.name AS place_name FROM complaints c JOIN places p ON p.place_id = c.place_id WHERE c.is_hidden = 0 AND c.status != 'WITHDRAWN'"
                ).fetchall()
                by_category = {}
                by_status = {"ACTIVE": 0, "ATTENTION": 0, "RESOLVED": 0, "EXPIRED": 0}
                by_place = {}
                for r in rows:
                    cat = r["category"]
                    by_category[cat] = by_category.get(cat, 0) + 1
                    eff = db.get_effective_status(dict(r), fset)
                    if eff in ("CONFIRMED_ACTIVE", "OWNER_ACKNOWLEDGED", "INVESTIGATING"):
                        by_status["ACTIVE"] += 1
                    elif eff in ("NEW_UNVERIFIED", "NEEDS_RECONFIRMATION", "DISPUTED", "RESOLUTION_SUBMITTED"):
                        by_status["ATTENTION"] += 1
                    elif eff == "RESOLVED":
                        by_status["RESOLVED"] += 1
                    else:
                        by_status["EXPIRED"] += 1
                    pid = r["place_id"]
                    if pid not in by_place:
                        by_place[pid] = {"placeId": pid, "placeName": r["place_name"], "count": 0}
                    by_place[pid]["count"] += 1

                self._send_json(
                    200,
                    {
                        "placesTracked": places_tracked,
                        "activeReports": by_status["ACTIVE"] + by_status["ATTENTION"],
                        "communityVerifications": verifications_count,
                        "resolvedIssues": by_status["RESOLVED"],
                        "totalComplaints": len(rows),
                        "byStatus": by_status,
                        "byCategory": sorted(
                            [{"category": k, "count": v} for k, v in by_category.items()],
                            key=lambda x: x["count"],
                            reverse=True,
                        ),
                        "topPlaces": sorted(by_place.values(), key=lambda x: x["count"], reverse=True)[:5],
                    },
                )
                return

            if path == "/api/auth/me":
                self._send_json(200, {"user": user})
                return

            if path == "/api/places":
                q = (query.get("q", [""])[0] or "").strip().lower()
                cat = query.get("category", ["ALL"])[0]
                status_filter = query.get("status", ["ALL"])[0]

                rows = conn.execute("SELECT * FROM places ORDER BY name ASC").fetchall()
                results = []
                for p in rows:
                    if q and not (
                        q in p["name"].lower()
                        or q in p["address"].lower()
                        or q in p["category"].lower()
                    ):
                        continue
                    if cat != "ALL" and p["category"] != cat:
                        continue
                    summary = db.compute_place_summary(conn, p["place_id"])
                    if status_filter != "ALL" and summary["color"] != status_filter:
                        continue
                    results.append(
                        {
                            "id": p["place_id"],
                            "name": p["name"],
                            "address": p["address"],
                            "category": p["category"],
                            "lat": p["latitude"],
                            "lng": p["longitude"],
                            "description": p["description"],
                            "isDemo": bool(p["is_demo"]),
                            "summary": summary,
                        }
                    )
                self._send_json(200, {"places": results})
                return

            if path.startswith("/api/places/"):
                place_id = path.split("/api/places/", 1)[1].strip("/")
                p = conn.execute("SELECT * FROM places WHERE place_id = ?", (place_id,)).fetchone()
                if not p:
                    self._send_json(404, {"error": "Place not found."})
                    return
                summary = db.compute_place_summary(conn, place_id)
                self._send_json(
                    200,
                    {
                        "place": {
                            "id": p["place_id"],
                            "name": p["name"],
                            "address": p["address"],
                            "category": p["category"],
                            "lat": p["latitude"],
                            "lng": p["longitude"],
                            "description": p["description"],
                            "isDemo": bool(p["is_demo"]),
                            "summary": summary,
                        }
                    },
                )
                return

            if path == "/api/geocode":
                q = (query.get("q", [""])[0] or "").strip()
                if len(q) < 3:
                    self._send_json(400, {"error": "Please enter at least 3 characters to search."})
                    return
                try:
                    url = (
                        "https://nominatim.openstreetmap.org/search?"
                        + urllib.parse.urlencode({"q": q, "format": "json", "limit": 5, "addressdetails": 1})
                    )
                    req = urllib.request.Request(
                        url,
                        headers={"User-Agent": "AccessPulse-Hackathon-Prototype/1.0"},
                    )
                    with urllib.request.urlopen(req, timeout=4) as resp:
                        raw_items = json.loads(resp.read().decode("utf-8"))
                    mapped = [
                        {
                            "displayName": item.get("display_name"),
                            "lat": float(item["lat"]),
                            "lng": float(item["lon"]),
                            "type": item.get("type", "place"),
                        }
                        for item in raw_items
                    ]
                    self._send_json(200, {"results": mapped})
                except Exception:
                    self._send_json(
                        503,
                        {
                            "error": "Live geocoding service is unavailable right now. Please select from our verified demo places instead.",
                            "results": [],
                        },
                    )
                return

            if path == "/api/me/dashboard":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                my_complaints = conn.execute(
                    """
                    SELECT c.*, p.name AS place_name
                    FROM complaints c
                    JOIN places p ON p.place_id = c.place_id
                    WHERE c.reporter_id = ?
                    ORDER BY c.created_at DESC
                    """,
                    (user["id"],),
                ).fetchall()
                complaints_out = []
                for row in my_complaints:
                    item = db.serialize_complaint(conn, row, include_reporter_id=True)
                    item["placeName"] = row["place_name"]
                    complaints_out.append(item)

                claims = conn.execute(
                    """
                    SELECT po.*, p.name AS place_name
                    FROM place_owners po
                    JOIN places p ON p.place_id = po.place_id
                    WHERE po.user_id = ?
                    ORDER BY po.submitted_at DESC
                    """,
                    (user["id"],),
                ).fetchall()

                self._send_json(
                    200,
                    {
                        "user": user,
                        "complaints": complaints_out,
                        "ownershipClaims": [
                            {
                                "id": c["owner_record_id"],
                                "placeId": c["place_id"],
                                "placeName": c["place_name"],
                                "relationship": c["relationship"],
                                "verificationStatus": c["verification_status"],
                                "adminNote": c["admin_note"],
                                "submittedAt": c["submitted_at"],
                            }
                            for c in claims
                        ],
                    },
                )
                return

            if path == "/api/owner/dashboard":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if not user["ownedPlaceIds"]:
                    self._send_json(403, {"error": "Owner access denied: no approved places linked to this account."})
                    return

                placeholders = ",".join("?" for _ in user["ownedPlaceIds"])
                owned_places = conn.execute(
                    f"SELECT * FROM places WHERE place_id IN ({placeholders}) ORDER BY name ASC",
                    tuple(user["ownedPlaceIds"]),
                ).fetchall()
                rows = conn.execute(
                    f"""
                    SELECT c.*, p.name AS place_name
                    FROM complaints c
                    JOIN places p ON p.place_id = c.place_id
                    WHERE c.place_id IN ({placeholders}) AND c.is_hidden = 0 AND c.status != 'WITHDRAWN'
                    ORDER BY c.last_updated_at DESC
                    """,
                    tuple(user["ownedPlaceIds"]),
                ).fetchall()

                complaints_out = []
                for r in rows:
                    item = db.serialize_complaint(conn, r)
                    item["placeName"] = r["place_name"]
                    complaints_out.append(item)

                self._send_json(
                    200,
                    {
                        "ownedPlaces": [
                            {"id": p["place_id"], "name": p["name"], "category": p["category"], "address": p["address"]}
                            for p in owned_places
                        ],
                        "complaints": complaints_out,
                    },
                )
                return

            if path == "/api/admin/dashboard":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return

                claims = conn.execute(
                    """
                    SELECT po.*, u.name AS user_name, u.email AS user_email, p.name AS place_name
                    FROM place_owners po
                    JOIN users u ON u.user_id = po.user_id
                    JOIN places p ON p.place_id = po.place_id
                    ORDER BY CASE po.verification_status WHEN 'PENDING' THEN 0 ELSE 1 END, po.submitted_at DESC
                    """
                ).fetchall()

                mod_reqs = conn.execute(
                    """
                    SELECT m.*, u.name AS requester_name, c.title AS complaint_title, c.place_id, p.name AS place_name, c.is_hidden
                    FROM moderation_requests m
                    JOIN users u ON u.user_id = m.requested_by
                    JOIN complaints c ON c.complaint_id = m.complaint_id
                    JOIN places p ON p.place_id = c.place_id
                    ORDER BY CASE m.status WHEN 'PENDING' THEN 0 ELSE 1 END, m.created_at DESC
                    """
                ).fetchall()

                audits = conn.execute(
                    """
                    SELECT a.*, u.name AS actor_name
                    FROM audit_logs a
                    LEFT JOIN users u ON u.user_id = a.actor_id
                    ORDER BY a.created_at DESC LIMIT 40
                    """
                ).fetchall()

                all_users = conn.execute(
                    "SELECT user_id, name, email, role, account_status, created_at FROM users ORDER BY created_at DESC"
                ).fetchall()
                all_places = conn.execute(
                    "SELECT place_id, name, address, category, latitude, longitude, is_demo FROM places ORDER BY name ASC"
                ).fetchall()

                counts = {
                    "users": len(all_users),
                    "places": len(all_places),
                    "complaints": conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0],
                    "pendingClaims": sum(1 for c in claims if c["verification_status"] == "PENDING"),
                    "pendingModeration": sum(1 for m in mod_reqs if m["status"] == "PENDING"),
                }

                self._send_json(
                    200,
                    {
                        "counts": counts,
                        "users": [
                            {
                                "id": u["user_id"],
                                "name": u["name"],
                                "email": u["email"],
                                "role": u["role"],
                                "accountStatus": u["account_status"],
                                "createdAt": u["created_at"],
                            }
                            for u in all_users
                        ],
                        "places": [
                            {
                                "id": p["place_id"],
                                "name": p["name"],
                                "address": p["address"],
                                "category": p["category"],
                                "lat": p["latitude"],
                                "lng": p["longitude"],
                                "isDemo": bool(p["is_demo"]),
                            }
                            for p in all_places
                        ],
                        "claims": [
                            {
                                "id": c["owner_record_id"],
                                "userId": c["user_id"],
                                "userName": c["user_name"],
                                "userEmail": c["user_email"],
                                "placeId": c["place_id"],
                                "placeName": c["place_name"],
                                "relationship": c["relationship"],
                                "verificationInfo": c["verification_info"],
                                "verificationStatus": c["verification_status"],
                                "adminNote": c["admin_note"],
                                "submittedAt": c["submitted_at"],
                            }
                            for c in claims
                        ],
                        "moderationRequests": [
                            {
                                "id": m["request_id"],
                                "complaintId": m["complaint_id"],
                                "complaintTitle": m["complaint_title"],
                                "placeName": m["place_name"],
                                "isHidden": bool(m["is_hidden"]),
                                "requesterName": m["requester_name"],
                                "reason": m["reason"],
                                "status": m["status"],
                                "reviewNote": m["review_note"],
                                "createdAt": m["created_at"],
                            }
                            for m in mod_reqs
                        ],
                        "auditLogs": [
                            {
                                "id": a["audit_id"],
                                "actorName": a["actor_name"] or "System",
                                "action": a["action"],
                                "targetType": a["target_type"],
                                "targetId": a["target_id"],
                                "details": a["details"],
                                "createdAt": a["created_at"],
                            }
                            for a in audits
                        ],
                    },
                )
                return

            if path == "/api/notifications":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 25",
                    (user["id"],),
                ).fetchall()
                unread_count = conn.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                    (user["id"],),
                ).fetchone()[0]
                self._send_json(
                    200,
                    {
                        "unreadCount": unread_count,
                        "notifications": [
                            {
                                "id": n["notification_id"],
                                "type": n["type"],
                                "message": n["message"],
                                "targetView": n["target_view"],
                                "targetPlaceId": n["target_place_id"],
                                "isRead": bool(n["is_read"]),
                                "createdAt": n["created_at"],
                            }
                            for n in rows
                        ],
                    },
                )
                return

            self._send_json(404, {"error": "API endpoint not found."})
        finally:
            conn.close()

    # --------------------------------------------------------
    # HTTP POST & PATCH
    # --------------------------------------------------------
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "Endpoint not found."})
            return

        conn = db.get_connection(self.db_path)
        try:
            try:
                body = self._read_json()
            except ValueError as err:
                self._send_json(400, {"error": str(err)})
                return

            user = self._get_authenticated_user(conn)

            # --- Auth ---
            if path == "/api/auth/register":
                name = (body.get("name") or "").strip()
                email = (body.get("email") or "").strip().lower()
                password = body.get("password") or ""
                if len(name) < 2 or "@" not in email or len(password) < 6:
                    self._send_json(400, {"error": "Provide a valid name, email, and password (min 6 characters)."})
                    return
                exists = conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
                if exists:
                    self._send_json(409, {"error": "An account with this email already exists."})
                    return
                uid = f"user-{secrets.token_hex(8)}"
                pw_hash, salt = db.hash_password(password)
                now_iso = db.utc_now_iso()
                conn.execute(
                    "INSERT INTO users (user_id, name, email, password_hash, password_salt, role, created_at) VALUES (?, ?, ?, ?, ?, 'USER', ?)",
                    (uid, name, email, pw_hash, salt, now_iso),
                )
                conn.commit()
                cookie = self._create_session_cookie(conn, uid)
                self._send_json(
                    201,
                    {"user": {"id": uid, "name": name, "email": email, "role": "USER", "ownedPlaceIds": []}},
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return

            if path == "/api/auth/login":
                email = (body.get("email") or "").strip().lower()
                password = body.get("password") or ""
                row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
                if not row or not db.verify_password(password, row["password_hash"], row["password_salt"]):
                    self._send_json(401, {"error": "Invalid email or password."})
                    return
                if row["account_status"] != "ACTIVE":
                    self._send_json(403, {"error": "Account is suspended."})
                    return
                cookie = self._create_session_cookie(conn, row["user_id"])
                owned = conn.execute(
                    "SELECT place_id FROM place_owners WHERE user_id = ? AND verification_status = 'APPROVED'",
                    (row["user_id"],),
                ).fetchall()
                self._send_json(
                    200,
                    {
                        "user": {
                            "id": row["user_id"],
                            "name": row["name"],
                            "email": row["email"],
                            "role": row["role"],
                            "ownedPlaceIds": [r["place_id"] for r in owned],
                        }
                    },
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return

            if path == "/api/auth/logout":
                token = self._get_session_token()
                if token:
                    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                    conn.commit()
                self._send_json(
                    200,
                    {"ok": True},
                    extra_headers=[("Set-Cookie", f"{SESSION_COOKIE_NAME}=; HttpOnly; Path=/; Max-Age=0")],
                )
                return

            if path == "/api/demo/reset":
                if os.environ.get("AP_DISABLE_DEMO_RESET") == "1":
                    self._send_json(403, {"error": "Demo reset is disabled in production mode."})
                    return
                db.seed_database(conn, force=True)
                self._send_json(200, {"ok": True})
                return

            if path == "/api/notifications/read":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if body.get("all"):
                    conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user["id"],))
                else:
                    nid = (body.get("notificationId") or "").strip()
                    if nid:
                        conn.execute(
                            "UPDATE notifications SET is_read = 1 WHERE notification_id = ? AND user_id = ?",
                            (nid, user["id"]),
                        )
                conn.commit()
                self._send_json(200, {"ok": True})
                return

            # --- Complaints ---
            if path == "/api/complaints":
                if not user:
                    self._send_json(401, {"error": "Please sign in to submit an accessibility report."})
                    return
                place_id = (body.get("placeId") or "").strip()
                category = (body.get("category") or "").strip()
                title = (body.get("title") or "").strip()
                description = (body.get("description") or "").strip()
                observed_at = (body.get("observedAt") or "").strip() or db.utc_now_iso()
                allow_distinct = bool(body.get("allowDistinct"))

                valid_cats = {c["id"] for c in db.REPORT_CATEGORIES}
                if not place_id or category not in valid_cats or len(title) < 5 or len(description) < 10:
                    self._send_json(
                        400,
                        {"error": "Provide a valid place, category, title (5+ chars), and description (10+ chars)."},
                    )
                    return
                place_row = conn.execute("SELECT name FROM places WHERE place_id = ?", (place_id,)).fetchone()
                if not place_row:
                    self._send_json(404, {"error": "Selected place does not exist."})
                    return

                # Harder Backend Duplicate Check
                open_same = conn.execute(
                    """
                    SELECT complaint_id, reporter_id, title, description, status, created_at
                    FROM complaints
                    WHERE place_id = ? AND category = ? AND is_hidden = 0
                      AND status NOT IN ('RESOLVED', 'EXPIRED', 'WITHDRAWN')
                    ORDER BY created_at DESC
                    """,
                    (place_id, category),
                ).fetchall()
                norm_new = f"{title} {description}".lower().strip()
                cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)
                for ex in open_same:
                    ex_payload = {
                        "id": ex["complaint_id"],
                        "title": ex["title"],
                        "status": ex["status"],
                        "sameReporter": ex["reporter_id"] == user["id"],
                    }
                    ex_dt = datetime.fromisoformat(ex["created_at"])
                    if ex_dt.tzinfo is None:
                        ex_dt = ex_dt.replace(tzinfo=timezone.utc)
                    if ex["reporter_id"] == user["id"] and ex_dt >= cutoff_24h:
                        self._send_json(
                            409,
                            {
                                "error": f"Duplicate blocked: You already have an open report in this category here (\"{ex['title']}\").",
                                "existingComplaint": ex_payload,
                            },
                        )
                        return
                    if not allow_distinct:
                        norm_ex = f"{ex['title']} {ex['description']}".lower().strip()
                        sim = difflib.SequenceMatcher(None, norm_new, norm_ex).ratio()
                        if title.lower() == ex["title"].strip().lower() or sim >= 0.62:
                            self._send_json(
                                409,
                                {
                                    "error": f"A similar open report already exists here (\"{ex['title']}\"). Confirm the existing report instead, or submit as a separate barrier.",
                                    "existingComplaint": ex_payload,
                                },
                            )
                            return

                try:
                    photo_filename = save_validated_image(body.get("photoDataUrl"))
                except ValueError as img_err:
                    self._send_json(400, {"error": str(img_err)})
                    return

                cid = f"rep-{secrets.token_hex(6)}"
                now_iso = db.utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO complaints (complaint_id, place_id, reporter_id, category, title, description, photo_path, status, verification_state, created_at, last_confirmed_at, last_updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'NEW_UNVERIFIED', 'AWAITING_CONFIRMATION', ?, ?, ?)
                    """,
                    (cid, place_id, user["id"], category, title, description, photo_filename, observed_at, now_iso, now_iso),
                )
                conn.execute(
                    "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, 'CONFIRM', 'Initial submission', ?)",
                    (f"ver-{secrets.token_hex(6)}", cid, user["id"], now_iso),
                )
                conn.execute(
                    "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Submitted report', NULL, 'NEW_UNVERIFIED', 'Initial observation logged.', ?)",
                    (f"hist-{secrets.token_hex(6)}", cid, user["id"], user["name"], now_iso),
                )
                # Notify approved owners of this place
                owners = conn.execute(
                    "SELECT user_id FROM place_owners WHERE place_id = ? AND verification_status = 'APPROVED'",
                    (place_id,),
                ).fetchall()
                for ow in owners:
                    if ow["user_id"] != user["id"]:
                        db.create_notification(
                            conn,
                            ow["user_id"],
                            "NEW_COMPLAINT",
                            f"New report at {place_row['name']}: \"{title}\"",
                            target_view="owner",
                            target_place_id=place_id,
                        )
                conn.commit()
                row = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                self._send_json(201, {"complaint": db.serialize_complaint(conn, row)})
                return

            # --- Community Verification ---
            if path.startswith("/api/complaints/") and path.endswith("/verify"):
                if not user:
                    self._send_json(401, {"error": "Please sign in to confirm, clear, or dispute a report."})
                    return
                cid = path.split("/")[3]
                rep = conn.execute("SELECT * FROM complaints WHERE complaint_id = ? AND is_hidden = 0", (cid,)).fetchone()
                if not rep:
                    self._send_json(404, {"error": "Complaint not found."})
                    return

                action = (body.get("action") or "").upper()
                note = (body.get("note") or "").strip()[:300]
                if action not in ("CONFIRM", "CLEAR", "DISPUTE", "REOPEN"):
                    self._send_json(400, {"error": "Invalid verification action."})
                    return

                now_iso = db.utc_now_iso()
                old_status = rep["status"]
                eff_status = db.get_effective_status(dict(rep), db.get_freshness_settings(conn))
                confirm_users, dispute_users = db.get_active_verification_stances(conn, cid)

                if action == "CONFIRM":
                    if user["id"] in confirm_users and eff_status != "NEEDS_RECONFIRMATION":
                        self._send_json(409, {"error": "You have already confirmed this report."})
                        return
                    conn.execute(
                        "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, 'CONFIRM', ?, ?)",
                        (f"ver-{secrets.token_hex(6)}", cid, user["id"], note or "Confirmed still present", now_iso),
                    )
                    confirm_users, dispute_users = db.get_active_verification_stances(conn, cid)
                    confirm_count = len(confirm_users)
                    dispute_count = len(dispute_users)

                    new_status = old_status
                    new_vstate = rep["verification_state"]
                    if confirm_count >= 2 and dispute_count == 0:
                        new_vstate = "COMMUNITY_CONFIRMED"
                        if old_status in ("NEW_UNVERIFIED", "NEEDS_RECONFIRMATION", "RESOLUTION_SUBMITTED", "DISPUTED"):
                            new_status = "CONFIRMED_ACTIVE"

                    conn.execute(
                        "UPDATE complaints SET status = ?, verification_state = ?, last_confirmed_at = ?, last_updated_at = ? WHERE complaint_id = ?",
                        (new_status, new_vstate, now_iso, now_iso, cid),
                    )
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Confirmed still present', ?, ?, ?, ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Community Visitor)", old_status, new_status, f"Independent confirmations: {confirm_count}.", now_iso),
                    )

                elif action == "CLEAR":
                    conn.execute(
                        "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, 'CLEAR', ?, ?)",
                        (f"ver-{secrets.token_hex(6)}", cid, user["id"], note or "Reported barrier cleared", now_iso),
                    )
                    conn.execute(
                        "UPDATE complaints SET status = 'RESOLVED', resolved_at = ?, last_confirmed_at = ?, last_updated_at = ? WHERE complaint_id = ?",
                        (now_iso, now_iso, now_iso, cid),
                    )
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Reported barrier cleared (Resolved)', ?, 'RESOLVED', 'Marked resolved by community confirmation; history preserved.', ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Community Visitor)", old_status, now_iso),
                    )

                elif action == "DISPUTE":
                    if user["id"] in dispute_users:
                        self._send_json(409, {"error": "You have already disputed this report."})
                        return
                    conn.execute(
                        "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, 'DISPUTE', ?, ?)",
                        (f"ver-{secrets.token_hex(6)}", cid, user["id"], note or "Disputed / conflicting observation", now_iso),
                    )
                    conn.execute(
                        "UPDATE complaints SET status = 'DISPUTED', verification_state = 'DISPUTED', last_updated_at = ? WHERE complaint_id = ?",
                        (now_iso, cid),
                    )
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Disputed / conflicting observation', ?, 'DISPUTED', ?, ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Community Visitor)", old_status, note or "Conflicting observation logged.", now_iso),
                    )

                elif action == "REOPEN":
                    if old_status != "RESOLVED":
                        self._send_json(400, {"error": "Only resolved reports can be reopened."})
                        return
                    conn.execute(
                        "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, 'CONFIRM', ?, ?)",
                        (f"ver-{secrets.token_hex(6)}", cid, user["id"], note or "Barrier reappeared", now_iso),
                    )
                    conn.execute(
                        "UPDATE complaints SET status = 'NEW_UNVERIFIED', verification_state = 'AWAITING_CONFIRMATION', resolved_at = NULL, last_confirmed_at = ?, last_updated_at = ? WHERE complaint_id = ?",
                        (now_iso, now_iso, cid),
                    )
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Barrier reappeared — Reopened', ?, 'NEW_UNVERIFIED', ?, ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Community Visitor)", old_status, note or "Visitor reported issue returned.", now_iso),
                    )

                if rep["reporter_id"] != user["id"]:
                    db.create_notification(
                        conn,
                        rep["reporter_id"],
                        f"VERIFY_{action}",
                        f"{user['name']} marked \"{rep['title']}\" as {action.lower()}.",
                        target_view="map",
                        target_place_id=rep["place_id"],
                    )
                conn.commit()
                updated = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                self._send_json(200, {"complaint": db.serialize_complaint(conn, updated)})
                return

            # --- Public User Flag ---
            if path.startswith("/api/complaints/") and path.endswith("/flag"):
                if not user:
                    self._send_json(401, {"error": "Please sign in to flag a report."})
                    return
                cid = path.split("/")[3]
                rep = conn.execute("SELECT 1 FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                if not rep:
                    self._send_json(404, {"error": "Complaint not found."})
                    return
                reason = (body.get("reason") or "").strip()
                if len(reason) < 5:
                    self._send_json(400, {"error": "Please provide a brief reason (at least 5 characters)."})
                    return
                now_iso = db.utc_now_iso()
                req_id = f"mod-{secrets.token_hex(6)}"
                conn.execute(
                    "INSERT INTO moderation_requests (request_id, complaint_id, requested_by, reason, status, created_at) VALUES (?, ?, ?, ?, 'PENDING', ?)",
                    (req_id, cid, user["id"], reason, now_iso),
                )
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, 'USER_FLAG_REPORT', 'COMPLAINT', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], cid, reason, now_iso),
                )
                conn.commit()
                self._send_json(201, {"requestId": req_id})
                return

            # --- Ownership Claim Request ---
            if path == "/api/ownership-claims":
                if not user:
                    self._send_json(401, {"error": "Please sign in to request place ownership."})
                    return
                place_id = (body.get("placeId") or "").strip()
                relationship = (body.get("relationship") or "").strip()
                verification_info = (body.get("verificationInfo") or "").strip()
                if not place_id or len(relationship) < 3 or len(verification_info) < 5:
                    self._send_json(400, {"error": "Please select a place and provide relationship & verification details."})
                    return
                place_exists = conn.execute("SELECT 1 FROM places WHERE place_id = ?", (place_id,)).fetchone()
                if not place_exists:
                    self._send_json(404, {"error": "Place not found."})
                    return
                existing = conn.execute(
                    "SELECT verification_status FROM place_owners WHERE user_id = ? AND place_id = ? AND verification_status IN ('PENDING', 'APPROVED')",
                    (user["id"], place_id),
                ).fetchone()
                if existing:
                    self._send_json(409, {"error": f"You already have an {existing['verification_status'].lower()} ownership record for this place."})
                    return
                oid = f"own-{secrets.token_hex(6)}"
                now_iso = db.utc_now_iso()
                conn.execute(
                    "INSERT INTO place_owners (owner_record_id, user_id, place_id, relationship, verification_info, verification_status, submitted_at) VALUES (?, ?, ?, ?, ?, 'PENDING', ?)",
                    (oid, user["id"], place_id, relationship, verification_info, now_iso),
                )
                conn.commit()
                self._send_json(201, {"claimId": oid, "status": "PENDING"})
                return

            # --- Place-Scoped Owner Actions (CRITICAL AUTHORIZATION) ---
            if path.startswith("/api/owner/complaints/") and path.endswith("/respond"):
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                cid = path.split("/")[4]
                rep = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                if not rep:
                    self._send_json(404, {"error": "Complaint not found."})
                    return
                # Enforce exact place_id ownership on backend
                if rep["place_id"] not in user["ownedPlaceIds"]:
                    self._send_json(403, {"error": "Forbidden: You do not have verified ownership for this place."})
                    return

                new_status = (body.get("status") or "").strip()
                response_text = (body.get("responseText") or "").strip()
                if new_status not in ALLOWED_OWNER_STAGES:
                    self._send_json(400, {"error": "Invalid owner handling status."})
                    return
                if len(response_text) < 5:
                    self._send_json(400, {"error": "Please enter an official response (at least 5 characters)."})
                    return

                now_iso = db.utc_now_iso()
                old_status = rep["status"]
                stage_label = ALLOWED_OWNER_STAGES[new_status]
                try:
                    photo_filename = save_validated_image(body.get("photoDataUrl"))
                except ValueError as img_err:
                    self._send_json(400, {"error": str(img_err)})
                    return

                conn.execute(
                    "INSERT INTO owner_responses (response_id, complaint_id, owner_user_id, handling_stage, response_text, photo_path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (f"resp-{secrets.token_hex(6)}", cid, user["id"], stage_label, response_text, photo_filename, now_iso),
                )
                conn.execute(
                    "UPDATE complaints SET status = ?, last_confirmed_at = ?, last_updated_at = ? WHERE complaint_id = ?",
                    (new_status, now_iso, now_iso, cid),
                )
                conn.execute(
                    "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Verified Owner)", f"Owner updated status to {stage_label}", old_status, new_status, response_text, now_iso),
                )
                if rep["reporter_id"] != user["id"]:
                    db.create_notification(
                        conn,
                        rep["reporter_id"],
                        "OWNER_RESPONSE",
                        f"Owner updated \"{rep['title']}\" to {stage_label}: {response_text[:80]}",
                        target_view="dashboard",
                        target_place_id=rep["place_id"],
                    )
                conn.commit()
                updated = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                self._send_json(200, {"complaint": db.serialize_complaint(conn, updated)})
                return

            if path.startswith("/api/owner/complaints/") and path.endswith("/moderation-request"):
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                cid = path.split("/")[4]
                rep = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
                if not rep:
                    self._send_json(404, {"error": "Complaint not found."})
                    return
                if rep["place_id"] not in user["ownedPlaceIds"]:
                    self._send_json(403, {"error": "Forbidden: You do not have verified ownership for this place."})
                    return

                reason = (body.get("reason") or "").strip()
                if len(reason) < 5:
                    self._send_json(400, {"error": "Please state a moderation reason (at least 5 characters)."})
                    return

                now_iso = db.utc_now_iso()
                req_id = f"mod-{secrets.token_hex(6)}"
                conn.execute(
                    "INSERT INTO moderation_requests (request_id, complaint_id, requested_by, reason, status, created_at) VALUES (?, ?, ?, ?, 'PENDING', ?)",
                    (req_id, cid, user["id"], reason, now_iso),
                )
                conn.execute(
                    "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Owner requested moderation review', ?, ?, ?, ?)",
                    (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Verified Owner)", rep["status"], rep["status"], reason, now_iso),
                )
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, 'OWNER_MODERATION_REQUEST', 'COMPLAINT', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], cid, reason, now_iso),
                )
                conn.commit()
                self._send_json(201, {"requestId": req_id})
                return

            # --- Admin Actions ---
            if path.startswith("/api/admin/claims/") and path.endswith("/review"):
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return
                claim_id = path.split("/")[4]
                decision = (body.get("decision") or "").upper()
                note = (body.get("note") or "").strip()
                if decision not in ("APPROVED", "REJECTED"):
                    self._send_json(400, {"error": "Decision must be APPROVED or REJECTED."})
                    return
                claim = conn.execute("SELECT * FROM place_owners WHERE owner_record_id = ?", (claim_id,)).fetchone()
                if not claim:
                    self._send_json(404, {"error": "Claim not found."})
                    return
                now_iso = db.utc_now_iso()
                conn.execute(
                    "UPDATE place_owners SET verification_status = ?, admin_note = ?, reviewed_by = ?, reviewed_at = ? WHERE owner_record_id = ?",
                    (decision, note, user["id"], now_iso, claim_id),
                )
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, ?, 'OWNERSHIP_CLAIM', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], f"CLAIM_{decision}", claim_id, note or decision, now_iso),
                )
                place_info = conn.execute("SELECT name FROM places WHERE place_id = ?", (claim["place_id"],)).fetchone()
                place_lbl = place_info["name"] if place_info else claim["place_id"]
                db.create_notification(
                    conn,
                    claim["user_id"],
                    f"CLAIM_{decision}",
                    f"Your ownership claim for {place_lbl} was {decision.lower()}.",
                    target_view="owner" if decision == "APPROVED" else "dashboard",
                    target_place_id=claim["place_id"],
                )
                conn.commit()
                self._send_json(200, {"ok": True})
                return

            if path.startswith("/api/admin/moderation/") and path.endswith("/review"):
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return
                req_id = path.split("/")[4]
                decision = (body.get("decision") or "").upper()
                note = (body.get("note") or "").strip()
                if decision not in ("HIDE_COMPLAINT", "MARK_RESOLVED", "DISMISS"):
                    self._send_json(400, {"error": "Invalid moderation decision."})
                    return
                mod_row = conn.execute("SELECT * FROM moderation_requests WHERE request_id = ?", (req_id,)).fetchone()
                if not mod_row:
                    self._send_json(404, {"error": "Moderation request not found."})
                    return

                now_iso = db.utc_now_iso()
                cid = mod_row["complaint_id"]
                req_status = "DISMISSED" if decision == "DISMISS" else "ACTION_TAKEN"
                conn.execute(
                    "UPDATE moderation_requests SET status = ?, reviewed_by = ?, review_note = ?, reviewed_at = ? WHERE request_id = ?",
                    (req_status, user["id"], note, now_iso, req_id),
                )
                if decision == "HIDE_COMPLAINT":
                    conn.execute("UPDATE complaints SET is_hidden = 1, last_updated_at = ? WHERE complaint_id = ?", (now_iso, cid))
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, note, created_at) VALUES (?, ?, ?, ?, 'Admin hid complaint', ?, ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Admin)", note or "Removed by moderator", now_iso),
                    )
                elif decision == "MARK_RESOLVED":
                    conn.execute(
                        "UPDATE complaints SET status = 'RESOLVED', resolved_at = ?, last_updated_at = ? WHERE complaint_id = ?",
                        (now_iso, now_iso, cid),
                    )
                    conn.execute(
                        "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Admin marked resolved', 'RESOLVED', ?, ?)",
                        (f"hist-{secrets.token_hex(6)}", cid, user["id"], f"{user['name']} (Admin)", note or "Resolved by admin review", now_iso),
                    )

                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, ?, 'MODERATION_REQUEST', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], f"MODERATION_{decision}", req_id, note or decision, now_iso),
                )
                conn.commit()
                self._send_json(200, {"ok": True})
                return

            if path == "/api/admin/places":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return
                name = (body.get("name") or "").strip()
                address = (body.get("address") or "").strip()
                category = (body.get("category") or "").strip()
                description = (body.get("description") or "").strip()
                try:
                    lat = float(body.get("lat"))
                    lng = float(body.get("lng"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "Valid numeric latitude and longitude are required."})
                    return
                if len(name) < 3 or len(address) < 5 or category not in db.PLACE_CATEGORIES:
                    self._send_json(400, {"error": "Provide a valid place name, address, and category."})
                    return
                if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
                    self._send_json(400, {"error": "Latitude must be [-90, 90] and longitude [-180, 180]."})
                    return

                pid = f"place-{secrets.token_hex(5)}"
                now_iso = db.utc_now_iso()
                conn.execute(
                    "INSERT INTO places (place_id, name, address, category, latitude, longitude, description, is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (pid, name, address, category, lat, lng, description, now_iso),
                )
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, 'ADMIN_CREATE_PLACE', 'PLACE', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], pid, f"{name} ({lat}, {lng})", now_iso),
                )
                conn.commit()
                self._send_json(201, {"placeId": pid})
                return

            if path.startswith("/api/admin/users/") and path.endswith("/status"):
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return
                target_uid = path.split("/")[4]
                if target_uid == user["id"]:
                    self._send_json(400, {"error": "You cannot suspend your own active admin account."})
                    return
                new_acct_status = (body.get("accountStatus") or "").upper()
                if new_acct_status not in ("ACTIVE", "SUSPENDED"):
                    self._send_json(400, {"error": "Account status must be ACTIVE or SUSPENDED."})
                    return
                target_user = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (target_uid,)).fetchone()
                if not target_user:
                    self._send_json(404, {"error": "User not found."})
                    return
                now_iso = db.utc_now_iso()
                conn.execute("UPDATE users SET account_status = ? WHERE user_id = ?", (new_acct_status, target_uid))
                if new_acct_status == "SUSPENDED":
                    conn.execute("DELETE FROM sessions WHERE user_id = ?", (target_uid,))
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, 'ADMIN_USER_STATUS', 'USER', ?, ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], target_uid, new_acct_status, now_iso),
                )
                conn.commit()
                self._send_json(200, {"ok": True})
                return

            if path == "/api/admin/settings":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                if user["role"] != "ADMIN":
                    self._send_json(403, {"error": "Administrator privileges required."})
                    return
                try:
                    half_life = float(body.get("halfLifeHours"))
                    reconfirm_h = float(body.get("reconfirmHours"))
                    expire_h = float(body.get("expireHours"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "Freshness thresholds must be valid numbers."})
                    return
                if half_life <= 0 or reconfirm_h <= 0 or expire_h <= reconfirm_h:
                    self._send_json(400, {"error": "Half-life and reconfirm hours must be > 0, and expire hours must exceed reconfirm hours."})
                    return

                now_iso = db.utc_now_iso()
                updates = {
                    "freshness_half_life_hours": str(half_life),
                    "reconfirm_threshold_hours": str(reconfirm_h),
                    "expire_threshold_hours": str(expire_h),
                }
                for k, v in updates.items():
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
                conn.execute(
                    "INSERT INTO audit_logs (audit_id, actor_id, action, target_type, target_id, details, created_at) VALUES (?, ?, 'ADMIN_UPDATE_FRESHNESS', 'SETTINGS', 'freshness', ?, ?)",
                    (f"aud-{secrets.token_hex(6)}", user["id"], f"H={half_life}h, reconfirm={reconfirm_h}h, expire={expire_h}h", now_iso),
                )
                conn.commit()
                self._send_json(200, {"ok": True})
                return

            if path == "/api/notifications":
                if not user:
                    self._send_json(401, {"error": "Sign in required."})
                    return
                rows = conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 25",
                    (user["id"],),
                ).fetchall()
                unread_count = conn.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                    (user["id"],),
                ).fetchone()[0]
                self._send_json(
                    200,
                    {
                        "unreadCount": unread_count,
                        "notifications": [
                            {
                                "id": n["notification_id"],
                                "type": n["type"],
                                "message": n["message"],
                                "targetView": n["target_view"],
                                "targetPlaceId": n["target_place_id"],
                                "isRead": bool(n["is_read"]),
                                "createdAt": n["created_at"],
                            }
                            for n in rows
                        ],
                    },
                )
                return

            self._send_json(404, {"error": "API endpoint not found."})
        finally:
            conn.close()

    def do_PATCH(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if not path.startswith("/api/complaints/"):
            self._send_json(404, {"error": "Endpoint not found."})
            return

        conn = db.get_connection(self.db_path)
        try:
            user = self._get_authenticated_user(conn)
            if not user:
                self._send_json(401, {"error": "Sign in required."})
                return
            try:
                body = self._read_json()
            except ValueError as err:
                self._send_json(400, {"error": str(err)})
                return

            cid = path.split("/api/complaints/", 1)[1].strip("/")
            rep = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
            if not rep:
                self._send_json(404, {"error": "Complaint not found."})
                return
            # CRITICAL: Regular users cannot edit or withdraw another user's complaint
            if rep["reporter_id"] != user["id"]:
                self._send_json(403, {"error": "Forbidden: You can only edit or withdraw your own complaints."})
                return

            now_iso = db.utc_now_iso()
            action = (body.get("action") or "EDIT").upper()
            if action == "WITHDRAW":
                conn.execute(
                    "UPDATE complaints SET status = 'WITHDRAWN', last_updated_at = ? WHERE complaint_id = ?",
                    (now_iso, cid),
                )
                conn.execute(
                    "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Reporter withdrew complaint', ?, 'WITHDRAWN', 'Withdrawn by original reporter.', ?)",
                    (f"hist-{secrets.token_hex(6)}", cid, user["id"], user["name"], rep["status"], now_iso),
                )
            else:
                title = (body.get("title") or "").strip()
                description = (body.get("description") or "").strip()
                if len(title) < 5 or len(description) < 10:
                    self._send_json(400, {"error": "Title (5+ chars) and description (10+ chars) are required."})
                    return
                conn.execute(
                    "UPDATE complaints SET title = ?, description = ?, last_updated_at = ? WHERE complaint_id = ?",
                    (title, description, now_iso, cid),
                )
                conn.execute(
                    "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, 'Reporter edited description', ?, ?, 'Updated by original reporter.', ?)",
                    (f"hist-{secrets.token_hex(6)}", cid, user["id"], user["name"], rep["status"], rep["status"], now_iso),
                )
            conn.commit()
            updated = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
            self._send_json(200, {"complaint": db.serialize_complaint(conn, updated, include_reporter_id=True)})
        finally:
            conn.close()


class AccessPulseHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second server bind over an existing server on the same port.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    init_app_db(db.DB_PATH)
    try:
        server = AccessPulseHTTPServer((host, port), AccessPulseHandler)
    except OSError as exc:
        raise SystemExit(
            f"Port {port} is already in use ({exc}). Stop any older server instance or set PORT=8080."
        ) from exc

    def _graceful_shutdown(signum, _frame):
        print(f"Received signal {signum}; shutting down AccessPulse gracefully...")
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            signal.signal(sig, _graceful_shutdown)

    print(f"AccessPulse full-stack server running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    run_server(host=host, port=port)
