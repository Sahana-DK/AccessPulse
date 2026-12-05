"""
AccessPulse — SQLite Database Schema, Security Helpers & Demo Seed Data
"""
import hashlib
import hmac
import math
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "accesspulse.db")
DB_PATH = os.environ.get("AP_DB_PATH", DEFAULT_DB_PATH)
FRESHNESS_HALF_LIFE_HOURS = 6.0
RECONFIRM_THRESHOLD_HOURS = 6.0
EXPIRE_THRESHOLD_HOURS = 48.0

REPORT_CATEGORIES = [
    {"id": "LIFT_UNAVAILABLE", "label": "Lift / elevator unavailable", "icon": "🛗"},
    {"id": "RAMP_BLOCKED", "label": "Wheelchair ramp blocked", "icon": "♿"},
    {"id": "ENTRANCE_BLOCKED", "label": "Accessible entrance blocked or unavailable", "icon": "🚪"},
    {"id": "FOOTPATH_OBSTRUCTED", "label": "Footpath or internal pathway obstructed", "icon": "🚧"},
    {"id": "CROSSING_INACCESSIBLE", "label": "Inaccessible pedestrian crossing", "icon": "🚸"},
    {"id": "TOILET_UNAVAILABLE", "label": "Accessible toilet unavailable or unusable", "icon": "🚻"},
    {"id": "PARKING_BLOCKED", "label": "Accessible parking unavailable or blocked", "icon": "🅿️"},
    {"id": "TEMPORARY_CONSTRUCTION", "label": "Temporary construction obstruction", "icon": "🏗️"},
    {"id": "SIGNAGE_ISSUE", "label": "Signage / wayfinding / tactile paving issue", "icon": "🪧"},
    {"id": "OTHER", "label": "Other accessibility issue", "icon": "ℹ️"},
]

PLACE_CATEGORIES = [
    "Metro station",
    "Hospital or clinic",
    "Library",
    "Railway station",
    "College or university",
    "Public park",
    "Shopping mall",
    "Government building",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hours_ago_iso(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def mins_ago_iso(mins: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=mins)).isoformat()


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    ).hex()
    return digest, salt


def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    candidate, _ = hash_password(password, salt)
    return hmac.compare_digest(candidate, stored_hash)


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            password_salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'USER',
            account_status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS places (
            place_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            address TEXT NOT NULL,
            category TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            is_demo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS place_owners (
            owner_record_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            place_id TEXT NOT NULL,
            relationship TEXT NOT NULL,
            verification_info TEXT NOT NULL,
            verification_status TEXT NOT NULL DEFAULT 'PENDING',
            admin_note TEXT,
            submitted_at TEXT NOT NULL,
            reviewed_by TEXT,
            reviewed_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY (place_id) REFERENCES places(place_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS complaints (
            complaint_id TEXT PRIMARY KEY,
            place_id TEXT NOT NULL,
            reporter_id TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            photo_path TEXT,
            status TEXT NOT NULL DEFAULT 'NEW_UNVERIFIED',
            verification_state TEXT NOT NULL DEFAULT 'AWAITING_CONFIRMATION',
            created_at TEXT NOT NULL,
            last_confirmed_at TEXT NOT NULL,
            last_updated_at TEXT NOT NULL,
            resolved_at TEXT,
            is_hidden INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (place_id) REFERENCES places(place_id) ON DELETE CASCADE,
            FOREIGN KEY (reporter_id) REFERENCES users(user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS verifications (
            verification_id TEXT PRIMARY KEY,
            complaint_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            verification_type TEXT NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS owner_responses (
            response_id TEXT PRIMARY KEY,
            complaint_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL,
            handling_stage TEXT NOT NULL,
            response_text TEXT NOT NULL,
            photo_path TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE,
            FOREIGN KEY (owner_user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS complaint_history (
            history_id TEXT PRIMARY KEY,
            complaint_id TEXT NOT NULL,
            actor_id TEXT,
            actor_label TEXT NOT NULL,
            action_type TEXT NOT NULL,
            old_status TEXT,
            new_status TEXT,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS moderation_requests (
            request_id TEXT PRIMARY KEY,
            complaint_id TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            reviewed_by TEXT,
            review_note TEXT,
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id) ON DELETE CASCADE,
            FOREIGN KEY (requested_by) REFERENCES users(user_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            audit_id TEXT PRIMARY KEY,
            actor_id TEXT,
            action TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            details TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS notifications (
            notification_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            type TEXT NOT NULL,
            message TEXT NOT NULL,
            target_view TEXT NOT NULL DEFAULT 'map',
            target_place_id TEXT,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        """
    )
    conn.commit()
    # Lightweight additive migration for existing SQLite files
    cols = {r[1] for r in conn.execute("PRAGMA table_info(owner_responses)").fetchall()}
    if "photo_path" not in cols:
        conn.execute("ALTER TABLE owner_responses ADD COLUMN photo_path TEXT;")
        conn.commit()

    defaults = {
        "freshness_half_life_hours": str(FRESHNESS_HALF_LIFE_HOURS),
        "reconfirm_threshold_hours": str(RECONFIRM_THRESHOLD_HOURS),
        "expire_threshold_hours": str(EXPIRE_THRESHOLD_HOURS),
    }
    for k, v in defaults.items():
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    conn.commit()


def create_notification(
    conn: sqlite3.Connection,
    user_id: str,
    notif_type: str,
    message: str,
    target_view: str = "map",
    target_place_id: str | None = None,
) -> None:
    """Insert an in-app notification row for a user."""
    conn.execute(
        """
        INSERT INTO notifications (notification_id, user_id, type, message, target_view, target_place_id, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            f"notif-{secrets.token_hex(6)}",
            user_id,
            notif_type,
            message,
            target_view,
            target_place_id,
            utc_now_iso(),
        ),
    )


def get_freshness_settings(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    mapping = {r["key"]: float(r["value"]) for r in rows}
    return {
        "halfLifeHours": mapping.get("freshness_half_life_hours", FRESHNESS_HALF_LIFE_HOURS),
        "reconfirmHours": mapping.get("reconfirm_threshold_hours", RECONFIRM_THRESHOLD_HOURS),
        "expireHours": mapping.get("expire_threshold_hours", EXPIRE_THRESHOLD_HOURS),
    }


def compute_freshness(last_confirmed_iso: str, settings: dict | None = None) -> dict:
    half_life = settings["halfLifeHours"] if settings else FRESHNESS_HALF_LIFE_HOURS
    reconfirm_h = settings["reconfirmHours"] if settings else RECONFIRM_THRESHOLD_HOURS
    expire_h = settings["expireHours"] if settings else EXPIRE_THRESHOLD_HOURS

    dt = datetime.fromisoformat(last_confirmed_iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    elapsed_hours = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)
    score = round(100.0 * math.pow(2.0, -elapsed_hours / half_life))
    if elapsed_hours > expire_h:
        label, tier = "Expired", "expired"
    elif elapsed_hours > reconfirm_h:
        label, tier = "Needs reconfirmation", "stale"
    else:
        label, tier = "Fresh", "fresh"
    return {
        "score": score,
        "label": label,
        "tier": tier,
        "elapsedHours": round(elapsed_hours, 2),
    }


def get_effective_status(row: dict, settings: dict | None = None) -> str:
    status = row["status"]
    if status in ("RESOLVED", "EXPIRED", "WITHDRAWN"):
        return status
    freshness = compute_freshness(row["last_confirmed_at"], settings)
    if freshness["tier"] == "expired":
        return "EXPIRED"
    if freshness["tier"] == "stale" and status != "DISPUTED":
        return "NEEDS_RECONFIRMATION"
    return status


def get_active_verification_stances(conn: sqlite3.Connection, cid: str) -> tuple[list[str], list[str]]:
    """Return active-cycle (confirm_users, dispute_users) using each user's latest stance since the last CLEAR."""
    verifs = conn.execute(
        "SELECT user_id, verification_type FROM verifications WHERE complaint_id = ? ORDER BY created_at ASC, rowid ASC",
        (cid,),
    ).fetchall()
    start_idx = 0
    for idx, v in enumerate(verifs):
        if v["verification_type"] == "CLEAR":
            start_idx = idx + 1
    stances: dict[str, str] = {}
    for v in verifs[start_idx:]:
        if v["verification_type"] in ("CONFIRM", "DISPUTE"):
            stances[v["user_id"]] = v["verification_type"]
    confirm_users = [uid for uid, st in stances.items() if st == "CONFIRM"]
    dispute_users = [uid for uid, st in stances.items() if st == "DISPUTE"]
    return confirm_users, dispute_users


def serialize_complaint(conn: sqlite3.Connection, row: sqlite3.Row, include_reporter_id: bool = False) -> dict:
    cid = row["complaint_id"]
    confirm_users, dispute_users = get_active_verification_stances(conn, cid)

    latest_owner_resp = conn.execute(
        """
        SELECT o.response_id, o.handling_stage, o.response_text, o.photo_path, o.created_at, u.name AS author_name
        FROM owner_responses o
        JOIN users u ON u.user_id = o.owner_user_id
        WHERE o.complaint_id = ?
        ORDER BY o.created_at DESC LIMIT 1
        """,
        (cid,),
    ).fetchone()

    history_rows = conn.execute(
        "SELECT history_id, actor_label, action_type, old_status, new_status, note, created_at FROM complaint_history WHERE complaint_id = ? ORDER BY created_at ASC",
        (cid,),
    ).fetchall()

    row_dict = dict(row)
    settings = get_freshness_settings(conn)
    eff_status = get_effective_status(row_dict, settings)
    freshness = compute_freshness(row_dict["last_confirmed_at"], settings)

    result = {
        "id": cid,
        "placeId": row_dict["place_id"],
        "category": row_dict["category"],
        "title": row_dict["title"],
        "description": row_dict["description"],
        "photoUrl": f"/uploads/{row_dict['photo_path']}" if row_dict["photo_path"] else None,
        "status": row_dict["status"],
        "effectiveStatus": eff_status,
        "verificationState": row_dict["verification_state"],
        "confirmations": confirm_users,
        "disputes": dispute_users,
        "freshness": freshness,
        "createdAt": row_dict["created_at"],
        "lastConfirmedAt": row_dict["last_confirmed_at"],
        "lastUpdatedAt": row_dict["last_updated_at"],
        "resolvedAt": row_dict["resolved_at"],
        "isHidden": bool(row_dict["is_hidden"]),
        "reporterLabel": "Community Contributor",
        "ownerResponse": (
            {
                "authorName": f"{latest_owner_resp['author_name']} (Verified Owner)",
                "handlingStage": latest_owner_resp["handling_stage"],
                "text": latest_owner_resp["response_text"],
                "photoUrl": f"/uploads/{latest_owner_resp['photo_path']}" if latest_owner_resp["photo_path"] else None,
                "updatedAt": latest_owner_resp["created_at"],
            }
            if latest_owner_resp
            else None
        ),
        "history": [
            {
                "id": h["history_id"],
                "actor": h["actor_label"],
                "action": h["action_type"],
                "oldStatus": h["old_status"],
                "newStatus": h["new_status"],
                "note": h["note"],
                "time": h["created_at"],
            }
            for h in history_rows
        ],
    }
    if include_reporter_id:
        result["reporterId"] = row_dict["reporter_id"]
    return result


def compute_place_summary(conn: sqlite3.Connection, place_id: str) -> dict:
    rows = conn.execute(
        "SELECT * FROM complaints WHERE place_id = ? AND is_hidden = 0 AND status != 'WITHDRAWN' ORDER BY last_updated_at DESC",
        (place_id,),
    ).fetchall()
    complaints = [serialize_complaint(conn, r) for r in rows]

    active_confirmed = []
    attention_needed = []
    resolved = []

    for c in complaints:
        eff = c["effectiveStatus"]
        if eff in ("CONFIRMED_ACTIVE", "OWNER_ACKNOWLEDGED", "INVESTIGATING"):
            active_confirmed.append(c)
        elif eff in ("NEW_UNVERIFIED", "NEEDS_RECONFIRMATION", "DISPUTED", "RESOLUTION_SUBMITTED"):
            attention_needed.append(c)
        elif eff == "RESOLVED":
            resolved.append(c)

    color = "GREEN"
    badge_class = "green"
    icon = "✓"
    short_label = "No Active Reports"
    reason = "No active or pending accessibility barriers are currently recorded for this sample location."

    if active_confirmed:
        color = "RED"
        badge_class = "red"
        icon = "⚠"
        short_label = "Active Barrier"
        extra = f" (+{len(attention_needed)} needing attention)" if attention_needed else ""
        reason = f"{len(active_confirmed)} confirmed active barrier{'s' if len(active_confirmed) > 1 else ''}{extra}."
    elif attention_needed:
        color = "YELLOW"
        badge_class = "yellow"
        icon = "⏳"
        short_label = "Needs Attention"
        parts = []
        unverified = sum(1 for c in attention_needed if c["effectiveStatus"] == "NEW_UNVERIFIED")
        stale = sum(1 for c in attention_needed if c["effectiveStatus"] == "NEEDS_RECONFIRMATION")
        disputed = sum(1 for c in attention_needed if c["effectiveStatus"] == "DISPUTED")
        res_sub = sum(1 for c in attention_needed if c["effectiveStatus"] == "RESOLUTION_SUBMITTED")
        if unverified:
            parts.append(f"{unverified} awaiting verification")
        if stale:
            parts.append(f"{stale} outdated / needs reconfirmation")
        if disputed:
            parts.append(f"{disputed} disputed")
        if res_sub:
            parts.append(f"{res_sub} resolution awaiting confirmation")
        reason = f"Needs attention: {', '.join(parts)}."

    latest_update = complaints[0]["lastUpdatedAt"] if complaints else None
    return {
        "color": color,
        "badgeClass": badge_class,
        "icon": icon,
        "shortLabel": short_label,
        "reason": reason,
        "activeCount": len(active_confirmed),
        "attentionCount": len(attention_needed),
        "resolvedCount": len(resolved),
        "totalCount": len(complaints),
        "latestUpdateIso": latest_update,
        "reports": complaints,
    }


def seed_database(conn: sqlite3.Connection, force: bool = False) -> None:
    existing = conn.execute("SELECT COUNT(*) FROM places").fetchone()[0]
    if existing > 0 and not force:
        return

    if force:
        conn.executescript(
            """
            DELETE FROM notifications;
            DELETE FROM audit_logs;
            DELETE FROM moderation_requests;
            DELETE FROM complaint_history;
            DELETE FROM owner_responses;
            DELETE FROM verifications;
            DELETE FROM complaints;
            DELETE FROM place_owners;
            DELETE FROM sessions;
            DELETE FROM places;
            DELETE FROM users;
            """
        )

    now_iso = utc_now_iso()

    # Demo accounts (passwords hashed with PBKDF2-SHA256)
    demo_users = [
        ("user-visitor-1", "Maya Lin", "maya.demo@accesspulse.example", "DemoPass123!", "USER"),
        ("user-owner-1", "Arjun Mehta", "arjun.demo@accesspulse.example", "DemoPass123!", "USER"),
        ("user-owner-2", "Priya Nair", "priya.demo@accesspulse.example", "DemoPass123!", "USER"),
        ("user-admin-1", "Rohan Kulkarni", "admin.demo@accesspulse.example", "AdminPass123!", "ADMIN"),
    ]
    for uid, name, email, pw, role in demo_users:
        h, s = hash_password(pw)
        conn.execute(
            "INSERT INTO users (user_id, name, email, password_hash, password_salt, role, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (uid, name, email, h, s, role, now_iso),
        )

    places = [
        ("place-metro-mg", "MG Road Metro Station (Sample Demo)", "Mahatma Gandhi Road, Ashok Nagar, Bengaluru", "Metro station", 12.9756, 77.6066, "Elevated transit station with concourse lifts, tactile pathways, and street-level ramps."),
        ("place-hospital-bowring", "Bowring & Lady Curzon Hospital (Sample Demo)", "Lady Curzon Road, Shivaji Nagar, Bengaluru", "Hospital or clinic", 12.9822, 77.6042, "Public hospital campus with outpatient ramps, accessible restrooms, and emergency bay."),
        ("place-library-central", "State Central Library (Sample Demo)", "Cubbon Park, Kasturba Road, Bengaluru", "Library", 12.9752, 77.5906, "Heritage public library with side ramp and ground-floor reading hall."),
        ("place-railway-ksr", "KSR Bengaluru Railway Station (Sample Demo)", "Gubbi Thotadappa Road, Majestic, Bengaluru", "Railway station", 12.9781, 77.5698, "Major rail hub with platform elevators, battery buggies, and ramp subways."),
        ("place-park-cubbon", "Cubbon Park East Gate (Sample Demo)", "Kasturba Road Entrance, Bengaluru", "Public park", 12.9763, 77.5929, "Public green space with paved pedestrian walkways and accessible rest stops."),
        ("place-college-central", "Central College Campus (Sample Demo)", "Dr. Ambedkar Veedhi, Sampangi Rama Nagar, Bengaluru", "College or university", 12.9746, 77.5855, "University campus with academic blocks, accessible auditorium entrance, and courtyard paths."),
        ("place-govt-vidhana", "Vidhana Soudha West Gate (Sample Demo)", "Ambedkar Veedhi, Bengaluru", "Government building", 12.9797, 77.5912, "Public civic complex with visitor gate ramps and accessible reception lobby."),
        ("place-mall-orion", "Orion Mall West Entrance (Sample Demo)", "Dr. Rajkumar Road, Rajajinagar, Bengaluru", "Shopping mall", 13.0110, 77.5550, "Multi-level retail center with accessible basement parking, lifts, and family restrooms."),
    ]
    for pid, name, addr, cat, lat, lng, desc in places:
        conn.execute(
            "INSERT INTO places (place_id, name, address, category, latitude, longitude, description, is_demo, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (pid, name, addr, cat, lat, lng, desc, now_iso),
        )

    # Approved per-place ownership records + 1 pending claim for admin demo
    owners = [
        ("own-1", "user-owner-1", "place-metro-mg", "Station Accessibility Lead", "Verified transit ops badge #MG-04", "APPROVED", "Approved for demo", hours_ago_iso(48), "user-admin-1", hours_ago_iso(47)),
        ("own-2", "user-owner-1", "place-hospital-bowring", "Campus Facilities Coordinator", "Hospital admin authorization letter", "APPROVED", "Approved for demo", hours_ago_iso(48), "user-admin-1", hours_ago_iso(47)),
        ("own-3", "user-owner-2", "place-library-central", "Chief Librarian Representative", "Library staff verification #SCL-12", "APPROVED", "Approved for demo", hours_ago_iso(48), "user-admin-1", hours_ago_iso(47)),
        ("own-4", "user-visitor-1", "place-park-cubbon", "Park Volunteer Coordinator", "Volunteer pass #CP-88 (awaiting verification)", "PENDING", None, hours_ago_iso(3), None, None),
    ]
    for oid, uid, pid, rel, vinfo, vstat, anote, sub_at, rev_by, rev_at in owners:
        conn.execute(
            "INSERT INTO place_owners (owner_record_id, user_id, place_id, relationship, verification_info, verification_status, admin_note, submitted_at, reviewed_by, reviewed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (oid, uid, pid, rel, vinfo, vstat, anote, sub_at, rev_by, rev_at),
        )

    # Seed Complaints
    complaints = [
        ("rep-101", "place-metro-mg", "user-visitor-1", "LIFT_UNAVAILABLE", "Exit B street-to-concourse lift out of service", 'The elevator near Exit B has an "Out of Order — Technician Notified" sign and barriers in front of the doors.', "INVESTIGATING", "COMMUNITY_CONFIRMED", hours_ago_iso(2.5), mins_ago_iso(28), mins_ago_iso(20), None),
        ("rep-102", "place-metro-mg", "user-owner-2", "TOILET_UNAVAILABLE", "Platform 2 accessible restroom lock repaired", "Latch was jammed earlier this week; accessible toilet door now opens cleanly.", "RESOLVED", "COMMUNITY_CONFIRMED", hours_ago_iso(26), hours_ago_iso(4), hours_ago_iso(4), hours_ago_iso(4)),
        ("rep-103", "place-hospital-bowring", "user-owner-2", "RAMP_BLOCKED", "OPD Wing B wheelchair ramp blocked by parked delivery vans", "Two supply vans parked directly across the lower landing of the OPD entrance ramp.", "NEW_UNVERIFIED", "AWAITING_CONFIRMATION", mins_ago_iso(35), mins_ago_iso(35), mins_ago_iso(35), None),
        ("rep-104", "place-library-central", "user-visitor-1", "FOOTPATH_OBSTRUCTED", "Side garden pathway blocked by fallen branch & cones", "Pathway leading to the step-free side entrance had maintenance cones placed around a fallen branch.", "NEW_UNVERIFIED", "AWAITING_CONFIRMATION", hours_ago_iso(11), hours_ago_iso(11), hours_ago_iso(11), None),
        ("rep-105", "place-railway-ksr", "user-owner-1", "ENTRANCE_BLOCKED", "Platform 1–4 foot-overbridge ramp gated for cable trenching", "Metal barricades block the main ramp approach near Gate 2 while utility trenching is underway.", "CONFIRMED_ACTIVE", "COMMUNITY_CONFIRMED", hours_ago_iso(3), mins_ago_iso(45), mins_ago_iso(45), None),
        ("rep-106", "place-college-central", "user-visitor-1", "CROSSING_INACCESSIBLE", "North gate curb cut flooded after morning watering", "One visitor noted standing water at the tactile crossing; another reported it had drained.", "DISPUTED", "DISPUTED", hours_ago_iso(4), hours_ago_iso(1.5), hours_ago_iso(1.5), None),
        ("rep-107", "place-park-cubbon", "user-owner-2", "TEMPORARY_CONSTRUCTION", "Weekend festival stage cleared from East Gate apron", "Temporary event fencing was dismantled; paved entrance path is clear again.", "RESOLVED", "COMMUNITY_CONFIRMED", hours_ago_iso(30), hours_ago_iso(6), hours_ago_iso(6), hours_ago_iso(6)),
    ]
    for cid, pid, rid, cat, title, desc, status, vstate, c_at, lc_at, lu_at, res_at in complaints:
        conn.execute(
            "INSERT INTO complaints (complaint_id, place_id, reporter_id, category, title, description, status, verification_state, created_at, last_confirmed_at, last_updated_at, resolved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cid, pid, rid, cat, title, desc, status, vstate, c_at, lc_at, lu_at, res_at),
        )

    verifs = [
        ("ver-1", "rep-101", "user-visitor-1", "CONFIRM", "Initial report", hours_ago_iso(2.5)),
        ("ver-2", "rep-101", "user-owner-2", "CONFIRM", "Verified lift doors locked.", mins_ago_iso(28)),
        ("ver-3", "rep-102", "user-owner-2", "CONFIRM", "Initial report", hours_ago_iso(26)),
        ("ver-4", "rep-102", "user-visitor-1", "CLEAR", "Verified repaired.", hours_ago_iso(4)),
        ("ver-5", "rep-103", "user-owner-2", "CONFIRM", "Initial report", mins_ago_iso(35)),
        ("ver-6", "rep-104", "user-visitor-1", "CONFIRM", "Initial report", hours_ago_iso(11)),
        ("ver-7", "rep-105", "user-owner-1", "CONFIRM", "Initial report", hours_ago_iso(3)),
        ("ver-8", "rep-105", "user-visitor-1", "CONFIRM", "Barricades still present.", mins_ago_iso(45)),
        ("ver-9", "rep-106", "user-visitor-1", "CONFIRM", "Initial report", hours_ago_iso(4)),
        ("ver-10", "rep-106", "user-owner-2", "DISPUTE", "Crossing appeared passable later.", hours_ago_iso(1.5)),
    ]
    for vid, cid, uid, vtype, note, c_at in verifs:
        conn.execute(
            "INSERT INTO verifications (verification_id, complaint_id, user_id, verification_type, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (vid, cid, uid, vtype, note, c_at),
        )

    owner_responses = [
        ("resp-1", "rep-101", "user-owner-1", "Investigating", "Maintenance crew is on-site inspecting the hydraulic relay. Exit A lift remains operational in the meantime.", mins_ago_iso(20)),
        ("resp-2", "rep-102", "user-owner-1", "Resolution Submitted", "Lock mechanism replaced and tested.", hours_ago_iso(5)),
    ]
    for rid, cid, uid, stage, text, c_at in owner_responses:
        conn.execute(
            "INSERT INTO owner_responses (response_id, complaint_id, owner_user_id, handling_stage, response_text, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (rid, cid, uid, stage, text, c_at),
        )

    histories = [
        ("hist-1", "rep-101", "user-visitor-1", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Initial observation logged.", hours_ago_iso(2.5)),
        ("hist-2", "rep-101", "user-owner-2", "Independent Visitor", "Confirmed still present", "NEW_UNVERIFIED", "CONFIRMED_ACTIVE", "Verified lift doors locked.", mins_ago_iso(28)),
        ("hist-3", "rep-101", "user-owner-1", "Arjun Mehta (Verified Owner)", "Owner acknowledged & investigating", "CONFIRMED_ACTIVE", "INVESTIGATING", "Maintenance crew inspecting relay.", mins_ago_iso(20)),
        ("hist-4", "rep-102", "user-owner-2", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Door latch jammed.", hours_ago_iso(26)),
        ("hist-5", "rep-102", "user-owner-1", "Arjun Mehta (Verified Owner)", "Submitted resolution", "CONFIRMED_ACTIVE", "RESOLUTION_SUBMITTED", "Hardware replaced.", hours_ago_iso(5)),
        ("hist-6", "rep-102", "user-visitor-1", "Maya Lin (Community Visitor)", "Confirmed barrier cleared", "RESOLUTION_SUBMITTED", "RESOLVED", "Verified usable.", hours_ago_iso(4)),
        ("hist-7", "rep-103", "user-owner-2", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Awaiting independent confirmation.", mins_ago_iso(35)),
        ("hist-8", "rep-104", "user-visitor-1", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Pathway narrowed by cones.", hours_ago_iso(11)),
        ("hist-9", "rep-105", "user-owner-1", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Barricades across ramp.", hours_ago_iso(3)),
        ("hist-10", "rep-105", "user-visitor-1", "Independent Visitor", "Confirmed still present", "NEW_UNVERIFIED", "CONFIRMED_ACTIVE", "Work still ongoing.", mins_ago_iso(45)),
        ("hist-11", "rep-106", "user-visitor-1", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Water pooling at curb cut.", hours_ago_iso(4)),
        ("hist-12", "rep-106", "user-owner-2", "Independent Visitor", "Disputed / conflicting observation", "NEW_UNVERIFIED", "DISPUTED", "Crossing appeared passable when checked.", hours_ago_iso(1.5)),
        ("hist-13", "rep-107", "user-owner-2", "Community Contributor", "Submitted report", None, "NEW_UNVERIFIED", "Event fencing blocking apron.", hours_ago_iso(30)),
        ("hist-14", "rep-107", "user-visitor-1", "Independent Visitor", "Marked resolved", "CONFIRMED_ACTIVE", "RESOLVED", "Fencing removed.", hours_ago_iso(6)),
    ]
    for hid, cid, aid, alabel, act, os_, ns_, note, c_at in histories:
        conn.execute(
            "INSERT INTO complaint_history (history_id, complaint_id, actor_id, actor_label, action_type, old_status, new_status, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (hid, cid, aid, alabel, act, os_, ns_, note, c_at),
        )

    conn.commit()
    # Lightweight additive migration for existing SQLite files
    cols = {r[1] for r in conn.execute("PRAGMA table_info(owner_responses)").fetchall()}
    if "photo_path" not in cols:
        conn.execute("ALTER TABLE owner_responses ADD COLUMN photo_path TEXT;")
        conn.commit()
