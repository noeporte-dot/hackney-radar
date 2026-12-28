"""
SQLite storage layer for Hackney Radar.
Handles listings, deduplication, user workflow states, settings, and demo seeding.
"""

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.scorer import score_listing

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "hackney_radar.db")

DEFAULT_SETTINGS = {
    "max_rent": 1400,
    "stretch_rent": 1500,
    "important_score_threshold": 7.5,
    "email_alerts_enabled": False,
    "recipient_email": "",
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_user": "",
    "smtp_password": "",
    "imap_enabled": False,
    "imap_host": "imap.gmail.com",
    "imap_user": "",
    "imap_password": "",
    "imap_folder": "INBOX",
    "poll_interval_minutes": 5,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_fingerprint(url: str, title: str, price_pcm: Optional[int], postcode: str) -> str:
    clean_url = (url or "").strip().split("?")[0].rstrip("/").lower()
    if clean_url and clean_url.startswith("http"):
        base = f"url:{clean_url}"
    else:
        norm_title = " ".join((title or "").lower().split())
        base = f"meta:{norm_title}|{price_pcm or 0}|{(postcode or '').upper()}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]


class RadarDB:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS listings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    portal TEXT NOT NULL,
                    url TEXT NOT NULL,
                    image_url TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    price_pcm INTEGER,
                    was_weekly INTEGER DEFAULT 0,
                    negotiable INTEGER DEFAULT 0,
                    property_type TEXT DEFAULT '1-bed',
                    bills_included INTEGER DEFAULT 0,
                    area TEXT DEFAULT '',
                    postcode TEXT DEFAULT '',
                    lat REAL,
                    lon REAL,
                    ring INTEGER DEFAULT 1,
                    ring_label TEXT DEFAULT 'Anillo 1',
                    distance_hackney_km REAL DEFAULT 0.0,
                    location_score REAL DEFAULT 0.0,
                    charm_score REAL DEFAULT 0.0,
                    value_score REAL DEFAULT 0.0,
                    total_score REAL DEFAULT 0.0,
                    is_rejected INTEGER DEFAULT 0,
                    reject_reason TEXT DEFAULT '',
                    is_important INTEGER DEFAULT 0,
                    important_reason TEXT DEFAULT '',
                    email_sent INTEGER DEFAULT 0,
                    pros_json TEXT DEFAULT '[]',
                    cons_json TEXT DEFAULT '[]',
                    tags_json TEXT DEFAULT '[]',
                    has_wood_floor INTEGER DEFAULT 0,
                    wood_confidence INTEGER DEFAULT 0,
                    wood_source TEXT DEFAULT '',
                    photo_analyzed INTEGER DEFAULT 0,
                    summary TEXT DEFAULT '',
                    suggested_message TEXT DEFAULT '',
                    status TEXT DEFAULT 'new',
                    notes TEXT DEFAULT '',
                    is_demo INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Safe migration for existing databases
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(listings)").fetchall()
            }
            for col_name, col_def in [
                ("has_wood_floor", "INTEGER DEFAULT 0"),
                ("wood_confidence", "INTEGER DEFAULT 0"),
                ("wood_source", "TEXT DEFAULT ''"),
                ("photo_analyzed", "INTEGER DEFAULT 0"),
            ]:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE listings ADD COLUMN {col_name} {col_def}")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    checked_count INTEGER DEFAULT 0,
                    added_count INTEGER DEFAULT 0,
                    important_count INTEGER DEFAULT 0,
                    message TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )

    def get_settings(self) -> Dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        with self._connect() as conn:
            for row in conn.execute("SELECT key, value FROM settings"):
                try:
                    result[row["key"]] = json.loads(row["value"])
                except json.JSONDecodeError:
                    result[row["key"]] = row["value"]
        # Environment overrides if DB values are blank
        env_map = {
            "recipient_email": "RADAR_RECIPIENT_EMAIL",
            "smtp_user": "RADAR_SMTP_USER",
            "smtp_password": "RADAR_SMTP_PASSWORD",
            "imap_user": "RADAR_IMAP_USER",
            "imap_password": "RADAR_IMAP_PASSWORD",
        }
        for k, env_k in env_map.items():
            if not result.get(k) and os.environ.get(env_k):
                result[k] = os.environ[env_k]
        return result

    def save_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed = set(DEFAULT_SETTINGS.keys())
        with self._connect() as conn:
            for k, v in updates.items():
                if k in allowed:
                    # Do not overwrite saved password with masked placeholder
                    if k in ("smtp_password", "imap_password") and v == "••••••••":
                        continue
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, json.dumps(v)),
                    )
        return self.get_settings()

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["pros"] = json.loads(d.pop("pros_json", "[]") or "[]")
        d["cons"] = json.loads(d.pop("cons_json", "[]") or "[]")
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        for bkey in ("was_weekly", "negotiable", "bills_included", "is_rejected", "is_important", "email_sent", "is_demo", "has_wood_floor", "photo_analyzed"):
            d[bkey] = bool(d.get(bkey))
        return d

    def upsert_listing(self, raw: dict, is_demo: bool = False) -> Dict[str, Any]:
        scored = score_listing(raw)
        settings = self.get_settings()
        thresh = float(settings.get("important_score_threshold", 7.5))
        if not scored["is_rejected"] and scored["total_score"] >= thresh and not scored["is_important"]:
            scored["is_important"] = True
            scored["important_reason"] = f"Supera umbral ({scored['total_score']} ≥ {thresh})"

        title = (raw.get("title") or f"{scored['property_type']} en {scored['area']}").strip()
        portal = (raw.get("portal") or "Manual").strip()
        url = (raw.get("url") or "").strip()
        fp = make_fingerprint(url, title, scored["price_pcm"], scored["postcode"])
        now = utc_now()

        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM listings WHERE fingerprint = ?", (fp,)).fetchone()
            if existing:
                # Enrich existing listing description if the new fetch includes floor area that was missing
                old_desc = existing["description"] or ""
                new_desc = raw.get("description") or ""
                if len(new_desc) > len(old_desc) and ("sq ft" in new_desc.lower() or "sq m" in new_desc.lower() or "m²" in new_desc.lower()):
                    conn.execute("UPDATE listings SET description = ?, updated_at = ? WHERE id = ?", (new_desc, now, existing["id"]))
                    existing = conn.execute("SELECT * FROM listings WHERE id = ?", (existing["id"],)).fetchone()
                return {"created": False, "listing": self._row_to_dict(existing)}

            cur = conn.execute(
                """
                INSERT INTO listings (
                    fingerprint, title, portal, url, image_url, description,
                    price_pcm, was_weekly, negotiable, property_type, bills_included,
                    area, postcode, lat, lon, ring, ring_label, distance_hackney_km,
                    location_score, charm_score, value_score, total_score,
                    is_rejected, reject_reason, is_important, important_reason,
                    email_sent, pros_json, cons_json, tags_json, summary,
                    suggested_message, status, notes, is_demo, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    0, ?, ?, ?, ?,
                    ?, 'new', ?, ?, ?, ?
                )
                """,
                (
                    fp, title, portal, url, raw.get("image_url") or "", raw.get("description") or "",
                    scored["price_pcm"], int(scored["was_weekly"]), int(scored["negotiable"]),
                    scored["property_type"], int(scored["bills_included"]),
                    scored["area"], scored["postcode"], scored["lat"], scored["lon"],
                    scored["ring"], scored["ring_label"], scored["distance_hackney_km"],
                    scored["location_score"], scored["charm_score"], scored["value_score"], scored["total_score"],
                    int(scored["is_rejected"]), scored["reject_reason"],
                    int(scored["is_important"]), scored["important_reason"],
                    json.dumps(scored["pros"], ensure_ascii=False),
                    json.dumps(scored["cons"], ensure_ascii=False),
                    json.dumps(scored["tags"], ensure_ascii=False),
                    scored["summary"], scored["suggested_message"],
                    raw.get("notes") or "", int(is_demo), now, now,
                ),
            )
            row = conn.execute("SELECT * FROM listings WHERE id = ?", (cur.lastrowid,)).fetchone()
            return {"created": True, "listing": self._row_to_dict(row)}

    def list_listings(
        self,
        include_rejected: bool = False,
        only_rejected: bool = False,
        ring: Optional[int] = None,
        prop_type: Optional[str] = None,
        status: Optional[str] = None,
        max_price: Optional[int] = None,
        only_important: bool = False,
        only_wood_floor: bool = False,
        area: Optional[str] = None,
        portal: Optional[str] = None,
        sort_by: str = "score",
    ) -> List[dict]:
        clauses = []
        params: List[Any] = []

        if only_rejected:
            clauses.append("is_rejected = 1")
        elif not include_rejected:
            clauses.append("is_rejected = 0")

        if ring is not None:
            clauses.append("ring = ?")
            params.append(ring)
        if prop_type and prop_type != "all":
            clauses.append("property_type = ?")
            params.append(prop_type)
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if max_price is not None:
            clauses.append("(price_pcm IS NULL OR price_pcm <= ?)")
            params.append(max_price)
        if only_important:
            clauses.append("is_important = 1")
        if only_wood_floor:
            clauses.append("has_wood_floor = 1")
        if area and area != "all":
            clauses.append("(LOWER(area) LIKE ? OR LOWER(title) LIKE ? OR LOWER(postcode) LIKE ?)")
            pat = f"%{area.strip().lower()}%"
            params.extend([pat, pat, pat])
        if portal and portal != "all":
            clauses.append("LOWER(portal) = ?")
            params.append(portal.strip().lower())

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        order_map = {
            "score": "total_score DESC, ring ASC, price_pcm ASC",
            "hackney": "ring ASC, distance_hackney_km ASC, total_score DESC",
            "charm": "charm_score DESC, total_score DESC",
            "price": "COALESCE(price_pcm, 9999) ASC, total_score DESC",
            "newest": "created_at DESC, total_score DESC",
        }
        order_sql = order_map.get(sort_by, order_map["score"])

        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM listings {where_sql} ORDER BY {order_sql}", params).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def get_listing(self, listing_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def update_listing_status(self, listing_id: int, status: Optional[str] = None, notes: Optional[str] = None) -> Optional[dict]:
        valid_statuses = {"new", "favorite", "contacted", "viewing", "discarded"}
        updates = []
        params: List[Any] = []
        if status in valid_statuses:
            updates.append("status = ?")
            params.append(status)
        if notes is not None:
            updates.append("notes = ?")
            params.append(notes)
        if not updates:
            return self.get_listing(listing_id)
        updates.append("updated_at = ?")
        params.append(utc_now())
        params.append(listing_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE listings SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def update_wood_analysis(self, listing_id: int, has_wood: bool, confidence: int, source: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE listings
                SET has_wood_floor = ?, wood_confidence = ?, wood_source = ?, photo_analyzed = 1, updated_at = ?
                WHERE id = ?
                """,
                (int(has_wood), int(confidence), source or "", utc_now(), listing_id),
            )

    def get_unanalyzed_listings(self, limit: int = 120) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM listings WHERE is_rejected = 0 AND photo_analyzed = 0 ORDER BY total_score DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def mark_email_sent(self, listing_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE listings SET email_sent = 1, updated_at = ? WHERE id = ?", (utc_now(), listing_id))

    def delete_listing(self, listing_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))
            return cur.rowcount > 0

    def clear_demo_listings(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM listings WHERE is_demo = 1")
            return cur.rowcount

    def log_sync(self, source: str, checked: int, added: int, important: int, message: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sync_log(source, checked_count, added_count, important_count, message, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (source, checked, added, important, message, utc_now()),
            )

    def get_stats(self) -> dict:
        with self._connect() as conn:
            total_active = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND status != 'discarded'").fetchone()[0]
            important_cnt = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND is_important = 1 AND status != 'discarded'").fetchone()[0]
            ring0 = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND ring = 0 AND status != 'discarded'").fetchone()[0]
            ring1 = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND ring = 1 AND status != 'discarded'").fetchone()[0]
            ring2 = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND ring = 2 AND status != 'discarded'").fetchone()[0]
            rejected = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 1").fetchone()[0]
            favorites = conn.execute("SELECT COUNT(*) FROM listings WHERE status IN ('favorite', 'contacted', 'viewing')").fetchone()[0]
            wood_floor_cnt = conn.execute("SELECT COUNT(*) FROM listings WHERE is_rejected = 0 AND has_wood_floor = 1 AND status != 'discarded'").fetchone()[0]
            demo_count = conn.execute("SELECT COUNT(*) FROM listings WHERE is_demo = 1").fetchone()[0]
            last_sync = conn.execute("SELECT * FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()
            return {
                "active": total_active,
                "important": important_cnt,
                "ring0": ring0,
                "ring1": ring1,
                "ring2": ring2,
                "rejected": rejected,
                "favorites": favorites,
                "wood_floor": wood_floor_cnt,
                "demo_count": demo_count,
                "last_sync": dict(last_sync) if last_sync else None,
            }

    def seed_demo_if_empty(self) -> int:
        with self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
            if cnt > 0:
                return 0

        demos = [
            {
                "title": "Charming 1-Bed Victorian Conversion with Bay Window & Shared Garden",
                "portal": "OpenRent",
                "url": "https://www.openrent.co.uk/properties-to-rent/hackney-greater-london",
                "price_pcm": 1395,
                "property_type": "1-bed",
                "area": "Lower Clapton",
                "postcode": "E5",
                "lat": 51.5538,
                "lon": -0.0502,
                "description": "Bright top-floor Victorian conversion on a quiet tree-lined street off Chatsworth Road. Features high ceilings, original sash windows, wooden floors, fireplace, separate kitchen and communal garden. Direct from private landlord.",
            },
            {
                "title": "Sunny Architectural Studio with Private Courtyard off Stoke Newington Church St",
                "portal": "OpenRent",
                "url": "https://www.openrent.co.uk/properties-to-rent/stoke-newington",
                "price_pcm": 1350,
                "property_type": "studio",
                "area": "Stoke Newington",
                "postcode": "N16",
                "lat": 51.5612,
                "lon": -0.0728,
                "description": "Stylish self-contained studio in a period property minutes from Clissold Park. Exposed brick accent wall, oak flooring, south-facing French doors to a private patio garden, newly refurbished kitchen.",
            },
            {
                "title": "1-Bed Period Garden Flat near Francis Road, Leyton",
                "portal": "Rightmove",
                "url": "https://www.rightmove.co.uk/property-to-rent/Leyton.html",
                "price_pcm": 1375,
                "property_type": "1-bed",
                "area": "Leyton",
                "postcode": "E10",
                "lat": 51.5608,
                "lon": -0.0095,
                "description": "Gorgeous Edwardian conversion 4 minutes from Francis Road cafés. Generous double bedroom, high ceilings, bay window, parquet flooring and direct access to a private rear garden. Quiet residential street.",
            },
            {
                "title": "Loft-Style 1 Bedroom Flat with Balcony overlooking Regent's Canal",
                "portal": "OnTheMarket",
                "url": "https://www.onthemarket.com/to-rent/flats-apartments/hackney/",
                "price_pcm": 1475,
                "property_type": "1-bed",
                "area": "Hackney Wick",
                "postcode": "E9",
                "lat": 51.5425,
                "lon": -0.0258,
                "description": "Warehouse conversion vibe with exposed brick, floor-to-ceiling windows, balcony with canal view, and open-plan living. Landlord open to sensible offers for immediate professional tenant.",
            },
            {
                "title": "Bright 1-Bed Victorian Flat near Upper Clapton & Springfield Park",
                "portal": "Zoopla",
                "url": "https://www.zoopla.co.uk/to-rent/flats/upper-clapton/",
                "price_pcm": 1320,
                "property_type": "1-bed",
                "area": "Upper Clapton",
                "postcode": "E5",
                "lat": 51.5649,
                "lon": -0.0568,
                "description": "Light and airy first-floor flat with sash windows, tall ceilings and separate kitchen. Moments from Clapton Overground and the River Lea.",
            },
            {
                "title": "Character 1-Bedroom Flat on Harringay Ladder with High Ceilings",
                "portal": "SpareRoom",
                "url": "https://www.spareroom.co.uk/flatshare/?search=Hackney",
                "price_pcm": 1295,
                "property_type": "1-bed",
                "area": "Harringay",
                "postcode": "N4",
                "lat": 51.5772,
                "lon": -0.0985,
                "description": "Whole 1-bed flat in a classic Victorian terrace on the Harringay Ladder. Bright dual aspect living room, original floorboards, bespoke shelves and access to a sunny shared garden.",
            },
            {
                "title": "Spacious 1-Bed Period Conversion near St James Street, Walthamstow",
                "portal": "Rightmove",
                "url": "https://www.rightmove.co.uk/property-to-rent/Walthamstow.html",
                "price_pcm": 1340,
                "property_type": "1-bed",
                "area": "Walthamstow",
                "postcode": "E17",
                "lat": 51.5812,
                "lon": -0.0320,
                "description": "10 mins direct train to Hackney Downs! Stylish Victorian conversion with bay window, wooden floors, modern kitchen and Juliet balcony. Close to Walthamstow Wetlands.",
            },
            {
                "title": "Compact Studio above shop on Mare Street",
                "portal": "Zoopla",
                "url": "https://www.zoopla.co.uk/to-rent/flats/mare-street-hackney/",
                "price_pcm": 1380,
                "property_type": "studio",
                "area": "Hackney Central",
                "postcode": "E8",
                "lat": 51.5462,
                "lon": -0.0550,
                "description": "Compact studio flat above a shop on busy main road. Basic studio layout, dated kitchen, no photos yet.",
            },
            # Junk examples to show the anti-junk filter works!
            {
                "title": "Large Studio Room in Hackney House Share (Shared Kitchen)",
                "portal": "SpareRoom",
                "url": "https://www.spareroom.co.uk/flatshare/example-junk-1",
                "price_pcm": 1150,
                "property_type": "studio",
                "area": "Dalston",
                "postcode": "E8",
                "description": "Bright double room marketed as studio in a 4-person house share with shared kitchen and communal bathroom.",
            },
            {
                "title": "Luxury Hackney Loft — Short Let Only (2 months)",
                "portal": "Rightmove",
                "url": "https://www.rightmove.co.uk/property-to-rent/example-junk-2",
                "price_pcm": 1400,
                "property_type": "1-bed",
                "area": "London Fields",
                "postcode": "E8",
                "description": "Short let serviced apartment available for 8 weeks only. Victorian conversion with exposed brick.",
            },
        ]
        added = 0
        for item in demos:
            res = self.upsert_listing(item, is_demo=True)
            if res["created"]:
                added += 1
        return added
