#!/usr/bin/env python3
"""
Hackney Radar — Web Server & Background Alert Engine (Zero External Dependencies).
Run with: python3 server.py [--port 8799]
"""

import argparse
import json
import mimetypes
import os
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# Ensure project root is on sys.path
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from concurrent.futures import ThreadPoolExecutor
from app.db import RadarDB
from app.geo import HACKNEY_ANCHOR, SAMER_LOCATION, estimate_walk_to_samer, get_portal_search_links
from app.ingest import ingest_candidates, parse_alert_blob, sync_imap_alerts
from app.live_fetch import fetch_all_live_listings
from app.notifier import render_alert_html, send_important_email
from app.photo_analyzer import analyze_listing_wood_floor
from app.scorer import extract_area_sqm

STATIC_DIR = os.path.join(ROOT_DIR, "app", "static")


def load_dotenv(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def analyze_pending_photos(db: RadarDB, max_items: int = 120) -> dict:
    """Analyze real photos (plus text) for wooden floors in parallel."""
    pending = db.get_unanalyzed_listings(limit=max_items)
    if not pending:
        return {"analyzed": 0, "wood_found": 0}

    def _work(item: dict):
        res = analyze_listing_wood_floor(
            image_url=item.get("image_url") or "",
            title=item.get("title") or "",
            description=item.get("description") or "",
            tags=item.get("tags") or [],
        )
        return item["id"], res

    wood_found = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for lid, res in ex.map(_work, pending):
            db.update_wood_analysis(lid, res["has_wood_floor"], res["wood_confidence"], res["wood_source"])
            if res["has_wood_floor"]:
                wood_found += 1
    return {"analyzed": len(pending), "wood_found": wood_found}


def run_full_sync(db: RadarDB) -> dict:
    """Pull REAL live listings from Rightmove + OnTheMarket, analyze photos for wood floors, and check IMAP."""
    live = fetch_all_live_listings()
    live_res = ingest_candidates(db, live["candidates"], source="live")
    photo_res = analyze_pending_photos(db, max_items=120)

    imap_msg = ""
    settings = db.get_settings()
    if settings.get("imap_enabled") and settings.get("imap_user") and settings.get("imap_password"):
        imap_res = sync_imap_alerts(db)
        imap_msg = f" · IMAP: {imap_res.get('message', '')}"

    err_msg = f" · Avisos: {'; '.join(live['errors'])}" if live["errors"] else ""
    summary = (
        f"En vivo: RM({live['rightmove_count']}) · OTM({live['onthemarket_count']}) · "
        f"SR({live.get('spareroom_count', 0)}) · LLW({live.get('llw_count', 0)}) · "
        f"GUM({live.get('gumtree_count', 0)}) → {live_res['added']} nuevos "
        f"({live_res['important_found']} importantes) · "
        f"🪵 {photo_res['wood_found']}/{photo_res['analyzed']} fotos madera"
        f"{imap_msg}{err_msg}"
    )
    return {
        "ok": True,
        "rightmove": live["rightmove_count"],
        "onthemarket": live["onthemarket_count"],
        "spareroom": live.get("spareroom_count", 0),
        "london_live_work": live.get("llw_count", 0),
        "gumtree": live.get("gumtree_count", 0),
        "checked": live_res["checked"],
        "added": live_res["added"],
        "important_found": live_res["important_found"],
        "photos_analyzed": photo_res["analyzed"],
        "wood_found": photo_res["wood_found"],
        "errors": live["errors"],
        "message": summary,
    }


class BackgroundPoller(threading.Thread):
    def __init__(self, db: RadarDB):
        super().__init__(daemon=True)
        self.db = db
        self.stop_event = threading.Event()
        self._last_live_ts = 0.0

    def run(self) -> None:
        # Initial live fetch shortly after startup so server passes healthcheck immediately
        time.sleep(2)
        while not self.stop_event.is_set():
            now = time.time()
            stats = self.db.get_stats()
            # Run live portal sync on empty DB or every 30 minutes
            if stats["active"] == 0 or (now - self._last_live_ts) >= 1800:
                try:
                    run_full_sync(self.db)
                    self._last_live_ts = time.time()
                except Exception:
                    pass

            settings = self.db.get_settings()
            interval = max(1, int(settings.get("poll_interval_minutes", 5)))
            if settings.get("imap_enabled") and settings.get("imap_user") and settings.get("imap_password"):
                try:
                    sync_imap_alerts(self.db)
                except Exception:
                    pass
            self.stop_event.wait(interval * 60)


def make_handler(db: RadarDB):
    class RadarHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            # Keep terminal output concise
            sys.stdout.write(f"[hackney-radar] {self.address_string()} - {format % args}\n")

        def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, content: str, status: int = HTTPStatus.OK) -> None:
            body = content.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}

        def _serve_static(self, rel_path: str) -> None:
            if rel_path in ("", "/"):
                rel_path = "index.html"
            safe = os.path.normpath(rel_path.lstrip("/"))
            if safe.startswith(".."):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            full = os.path.join(STATIC_DIR, safe)
            if not os.path.isfile(full):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            ctype, _ = mimetypes.guess_type(full)
            with open(full, "rb") as fh:
                data = fh.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", (ctype or "application/octet-stream") + ("; charset=utf-8" if (ctype or "").startswith("text/") or ctype == "application/javascript" else ""))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json({"status": "ok", "service": "hackney-radar"})
                return

            if path == "/api/listings":
                ring_val = qs.get("ring", [None])[0]
                ring_int = int(ring_val) if ring_val in ("0", "1", "2") else None
                max_price_val = qs.get("max_price", [None])[0]
                max_price_int = int(max_price_val) if max_price_val and max_price_val.isdigit() else None
                sort_param = qs.get("sort", ["score"])[0]
                area_param = qs.get("area", ["all"])[0]
                portal_param = qs.get("portal", ["all"])[0]
                listings = db.list_listings(
                    include_rejected=qs.get("include_rejected", ["0"])[0] == "1",
                    only_rejected=qs.get("only_rejected", ["0"])[0] == "1",
                    ring=ring_int,
                    prop_type=qs.get("property_type", ["all"])[0],
                    status=qs.get("status", ["all"])[0],
                    max_price=max_price_int,
                    only_important=qs.get("only_important", ["0"])[0] == "1",
                    only_wood_floor=qs.get("wood_floor", ["0"])[0] == "1",
                    area=area_param,
                    portal=portal_param,
                    sort_by="score" if sort_param == "samer" else sort_param,
                )
                for item in listings:
                    w_km, w_min = estimate_walk_to_samer(item.get("lat"), item.get("lon"))
                    item["walk_samer_km"] = w_km
                    item["walk_samer_mins"] = w_min
                    item["area_sqm"] = extract_area_sqm(f"{item.get('title') or ''} {item.get('description') or ''}")
                if sort_param == "samer":
                    listings.sort(key=lambda x: (x["walk_samer_mins"] is None, x["walk_samer_mins"] or 9999))
                self._send_json({
                    "listings": listings,
                    "stats": db.get_stats(),
                    "anchor": {"lat": HACKNEY_ANCHOR[0], "lon": HACKNEY_ANCHOR[1]},
                    "samer": SAMER_LOCATION,
                })
                return

            if path == "/api/portals":
                settings = db.get_settings()
                stretch = int(settings.get("stretch_rent") or 1450)
                self._send_json({"portals": get_portal_search_links(min(stretch, 1450))})
                return

            if path == "/api/settings":
                s = db.get_settings()
                safe = dict(s)
                if safe.get("smtp_password"):
                    safe["smtp_password"] = "••••••••"
                if safe.get("imap_password"):
                    safe["imap_password"] = "••••••••"
                self._send_json({"settings": safe})
                return

            if path.startswith("/api/listings/") and path.endswith("/email-preview"):
                try:
                    lid = int(path.split("/")[3])
                except (IndexError, ValueError):
                    self._send_json({"error": "ID inválido"}, HTTPStatus.BAD_REQUEST)
                    return
                item = db.get_listing(lid)
                if not item:
                    self._send_json({"error": "No encontrado"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_html(render_alert_html(item))
                return

            self._serve_static(path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()
            except json.JSONDecodeError:
                self._send_json({"error": "JSON inválido"}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/listings":
                res = ingest_candidates(db, [body], source="manual")
                self._send_json(res, HTTPStatus.CREATED)
                return

            if path == "/api/ingest/paste":
                raw_text = (body.get("raw_text") or "").strip()
                subject = (body.get("subject") or "").strip()
                if not raw_text:
                    self._send_json({"error": "Pega el texto o email de alerta primero."}, HTTPStatus.BAD_REQUEST)
                    return
                candidates = parse_alert_blob(raw_text, subject=subject)
                res = ingest_candidates(db, candidates, source="paste")
                self._send_json(res, HTTPStatus.CREATED)
                return

            if path == "/api/sync":
                res = run_full_sync(db)
                self._send_json(res)
                return

            if path == "/api/analyze-photos":
                res = analyze_pending_photos(db, max_items=150)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/settings":
                saved = db.save_settings(body)
                safe = dict(saved)
                if safe.get("smtp_password"):
                    safe["smtp_password"] = "••••••••"
                if safe.get("imap_password"):
                    safe["imap_password"] = "••••••••"
                self._send_json({"ok": True, "settings": safe})
                return

            if path == "/api/email/test":
                settings = db.get_settings()
                # Pick top active listing for realistic test email
                top = db.list_listings(only_important=True) or db.list_listings()
                sample = top[0] if top else {
                    "title": "Test Alert — Charming 1-Bed Victorian Flat in Hackney",
                    "area": "Lower Clapton",
                    "postcode": "E5",
                    "ring_label": "Hackney Core",
                    "portal": "OpenRent",
                    "url": "https://www.openrent.co.uk/",
                    "price_pcm": 1390,
                    "property_type": "1-bed",
                    "total_score": 9.1,
                    "charm_score": 8.9,
                    "important_reason": "Email de prueba de Julio Juan busca piso",
                    "pros": ["En pleno Lower Clapton (Hackney Core)", "1-Bedroom completo", "Techos altos y jardín"],
                    "cons": [],
                    "suggested_message": "Hi there, I'm Julio and would love to view this flat.",
                }
                ok, msg = send_important_email(sample, settings)
                self._send_json({"ok": ok, "message": msg})
                return

            if path == "/api/demo/clear":
                removed = db.clear_demo_listings()
                self._send_json({"ok": True, "removed": removed})
                return

            if path == "/api/demo/seed":
                added = db.seed_demo_if_empty()
                self._send_json({"ok": True, "added": added})
                return

            self._send_json({"error": "Ruta no encontrada"}, HTTPStatus.NOT_FOUND)

        def do_PATCH(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/listings/"):
                try:
                    lid = int(path.split("/")[3])
                except (IndexError, ValueError):
                    self._send_json({"error": "ID inválido"}, HTTPStatus.BAD_REQUEST)
                    return
                body = self._read_json_body()
                updated = db.update_listing_status(lid, status=body.get("status"), notes=body.get("notes"))
                if not updated:
                    self._send_json({"error": "No encontrado"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "listing": updated})
                return
            self._send_json({"error": "Ruta no encontrada"}, HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/listings/"):
                try:
                    lid = int(path.split("/")[3])
                except (IndexError, ValueError):
                    self._send_json({"error": "ID inválido"}, HTTPStatus.BAD_REQUEST)
                    return
                deleted = db.delete_listing(lid)
                self._send_json({"ok": deleted})
                return
            self._send_json({"error": "Ruta no encontrada"}, HTTPStatus.NOT_FOUND)

    return RadarHandler


def main() -> None:
    env_port = os.environ.get("PORT")
    default_host = "0.0.0.0" if env_port else "127.0.0.1"
    default_port = int(env_port) if env_port else 8799

    parser = argparse.ArgumentParser(description="Hackney Radar Web Server")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--with-demo", action="store_true", help="Seed fictional demo listings on empty DB")
    args = parser.parse_args()

    load_dotenv(os.path.join(ROOT_DIR, ".env"))
    db = RadarDB()
    if args.with_demo:
        db.seed_demo_if_empty()

    poller = BackgroundPoller(db)
    poller.start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(db))
    print(f"🚀 Julio Juan busca piso activo en http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDeteniendo Hackney Radar...")
        poller.stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
