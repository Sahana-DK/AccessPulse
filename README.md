# AccessPulse — Civic-Tech Accessibility Intelligence Platform

> **"Accessibility that changes. Information that keeps up."**  
> **Primary Message:** *Know before you go.*

AccessPulse is a responsive full-stack civic-tech application (**HTML/CSS/JS + Leaflet + Python + SQLite**) that tracks **temporary accessibility barriers** in public spaces (broken lifts, blocked ramps, obstructed pathways) using separate **Verification** and **Freshness** signals, independent community confirmation, single-account per-place ownership, and administrator moderation.

---

## Quick Start

Zero external packages (`pip` or `npm`) are required — the backend runs entirely on Python 3's standard library (`http.server`, `sqlite3`, `hashlib`).

```powershell
python app_server.py
```

Open **http://127.0.0.1:8000** in your browser.

---

## Architecture & File Structure

| File | Purpose |
| :--- | :--- |
| [app_server.py](file:///c:/Users/HP/Desktop/hackthon/app_server.py) | Threaded HTTP server + REST API, session cookies, image validation (`uploads/`), and server-side RBAC |
| [db.py](file:///c:/Users/HP/Desktop/hackthon/db.py) | SQLite schema (10 tables), PBKDF2-SHA256 password hashing, Freshness Engine, and demo seed data |
| [index.html](file:///c:/Users/HP/Desktop/hackthon/index.html) | Responsive multi-view civic-tech frontend (Home, Map, Verify Queue, Report, My Dashboard, Owner, Admin, About) |
| [styles.css](file:///c:/Users/HP/Desktop/hackthon/styles.css) | Accessible high-contrast design system with RED / YELLOW / GREEN status badges + icons/labels |
| [app.js](file:///c:/Users/HP/Desktop/hackthon/app.js) | Frontend controller, Leaflet + OpenStreetMap (with automatic offline vector fallback), and API integration |
| [test_accesspulse.py](file:///c:/Users/HP/Desktop/hackthon/test_accesspulse.py) | Automated end-to-end API, RBAC, and workflow test suite |

*(Legacy initial static files `server.js` and `data.js` are retained for reference and superseded by `app_server.py` and `db.py`.)*

---

## Key Features Implemented

1. **Responsive Homepage:** *"Know before you go."* hero, live place-search autocomplete, RED / YELLOW / GREEN status legend with mandatory **Green-Status Disclaimer**, and live SQLite snapshot counters.
2. **Searchable Map & Accessible List View:** Leaflet + OpenStreetMap markers (with automatic offline vector grid fallback), category & status filters, OpenStreetMap Nominatim address lookup (`/api/geocode`), and an accessible List View toggle.
3. **Place Details & Report History:** Displays overall marker status & plain-language reason, Active / Needs Attention / Resolved counts, separate **Verification** and **Freshness** badges, owner responses (with optional resolution photo), expandable audit history, and **Still Present / Barrier Cleared / Dispute / Reopen / Flag** actions.
4. **Community Verification Queue (`Verify Queue`):** Central queue of all reports awaiting confirmation, needing reconfirmation, disputed, or awaiting resolution confirmation.
5. **Report Issue Form:** Place & category selectors, duplicate-report notice, title/description validation, observation timestamp, and validated PNG/JPEG/WEBP photo upload.
6. **Single-Account + Per-Place Owner Dashboard:** One account works everywhere. Owners view KPIs and complaints **only** for their admin-approved places, post official responses with optional resolution photos, update handling progress (`Acknowledged`, `Investigating`, `Resolution Submitted`), and submit moderation review requests without deleting original reports.
7. **User Dashboard (`My Dashboard`):** Edit or withdraw own eligible reports inline, view owner responses, and submit place ownership claims.
8. **Admin Dashboard & Live Analytics:** Approve/reject ownership claims, review moderation flags, add new public places, suspend/reactivate user accounts, tune Freshness Engine thresholds, inspect the audit log, and view category analytics (`/api/analytics`).

---

## Accessibility Freshness Engine & Limitations

- **Verification vs. Freshness:** Verification reflects community/owner evidence (`Awaiting confirmation`, `Community-confirmed`, `Owner response received`, `Disputed`). Freshness measures recency via $F = 100 \times 2^{-t / H}$ (default $H = 6\text{h}$, reconfirm $> 6\text{h}$, expire $> 48\text{h}$, configurable by Admin). Freshness is **not** a probability of truth.
- **Green-Status Disclaimer:** Green means zero active or pending complaints are currently recorded on AccessPulse — it does **not** certify full physical accessibility.
- **Seeded Demo Data:** Initial places and sample complaints are fictional demonstration records clearly labelled in the UI.

---

## Local Demo Accounts (Seeded in SQLite)

| Name | Role / Scope | Email | Password |
| :--- | :--- | :--- | :--- |
| Maya Lin | Community Visitor (0 owner places; 1 pending claim) | `maya.demo@accesspulse.example` | `DemoPass123!` |
| Arjun Mehta | Verified Owner (`MG Road Metro` & `Bowring Hospital`) + Visitor elsewhere | `arjun.demo@accesspulse.example` | `DemoPass123!` |
| Priya Nair | Verified Owner (`State Central Library`) + Visitor elsewhere | `priya.demo@accesspulse.example` | `DemoPass123!` |
| Rohan Kulkarni | Platform Administrator | `admin.demo@accesspulse.example` | `AdminPass123!` |

---

## Automated Tests

```powershell
python test_accesspulse.py
```

---

## Render Free Deployment & Temporary Data Notice

A Render Blueprint is included in [render.yaml](file:///c:/Users/HP/Desktop/hackthon/render.yaml) (`plan: free`, no persistent disk):

- **Environment Variables:** `HOST=0.0.0.0`, `AP_DISABLE_DEMO_RESET=0` (keeps **Reset Demo DB** active for judges), `AP_DB_PATH=./accesspulse.db`, `AP_UPLOADS_DIR=./uploads`.
- **Automatic Cold-Start Initialization:** On every startup, `init_app_db()` creates the SQLite schema and seeds demo places, accounts, and sample reports automatically if the database file is missing.
- **Temporary Storage Notice (Important):** Render's Free tier uses an ephemeral filesystem. Any newly registered accounts, user-submitted barrier reports, confirmations, owner updates, and **uploaded image files (`uploads/`)** are temporary and will reset to the seeded demo dataset when the service sleeps after inactivity, restarts, or redeploys.
- **Rollback / Take Offline:** In the Render Dashboard, use **Deploys → Rollback** to revert to a previous deploy, or **Settings → Suspend Service** to take the site offline immediately without deleting code.

