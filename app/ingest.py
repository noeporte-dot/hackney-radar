"""
Ingestion pipeline for Hackney Radar:
1. Parses instant alert emails from Rightmove, Zoopla, OpenRent, OnTheMarket, SpareRoom via IMAP.
2. Parses pasted email alert text or listing snippets directly from the web UI.
3. Deduplicates, scores, persists, and sends Email Alerts ONLY for Important gems.
"""

import email
import imaplib
import re
from email.header import decode_header
from html import unescape
from typing import Dict, List, Optional, Tuple

from app.db import RadarDB
from app.notifier import send_important_email

PORTAL_DOMAINS = [
    ("openrent.co.uk", "OpenRent"),
    ("rightmove.co.uk", "Rightmove"),
    ("zoopla.co.uk", "Zoopla"),
    ("onthemarket.com", "OnTheMarket"),
    ("spareroom.co.uk", "SpareRoom"),
    ("sharetobuy.com", "Share to Buy"),
    ("londonlivework.co.uk", "London Live Work"),
    ("gumtree.com", "Gumtree"),
]

LISTING_URL_PATTERNS = [
    re.compile(r"https?://(?:www\.)?rightmove\.co\.uk/properties/[0-9]+[^\s\"'<>]*", re.I),
    re.compile(r"https?://(?:www\.)?zoopla\.co\.uk/to-rent/details/[0-9]+[^\s\"'<>]*", re.I),
    re.compile(r"https?://(?:www\.)?openrent\.co\.uk/property-to-rent/[^\s\"'<>]+", re.I),
    re.compile(r"https?://(?:www\.)?onthemarket\.com/details/[0-9]+[^\s\"'<>]*", re.I),
    re.compile(r"https?://(?:www\.)?spareroom\.co\.uk/flatshare/flatshare_detail\.pl\?[^\s\"'<>]+", re.I),
    re.compile(r"https?://(?:www\.)?sharetobuy\.com/properties/[0-9]+[^\s\"'<>]*", re.I),
]

GENERIC_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
IMG_URL_RE = re.compile(r"https?://[^\s\"'<>]+\.(?:jpg|jpeg|png|webp)(?:\?[^\s\"'<>]*)?", re.I)


def detect_portal(text: str) -> str:
    low = (text or "").lower()
    for domain, name in PORTAL_DOMAINS:
        if domain in low:
            return name
    return "Manual"


def strip_html(raw_html: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p>|</div>|</tr>|</li>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_alert_blob(raw_text: str, subject: str = "", default_portal: str = "") -> List[dict]:
    """
    Extract one or more candidate listings from a portal alert email body (HTML or plain text)
    or from a pasted listing snippet in the UI.
    """
    plain = strip_html(raw_text) if ("<html" in raw_text.lower() or "<a " in raw_text.lower() or "<div" in raw_text.lower()) else raw_text
    portal = default_portal or detect_portal(raw_text + " " + subject)

    urls: List[str] = []
    for pat in LISTING_URL_PATTERNS:
        for m in pat.findall(raw_text):
            clean = unescape(m).rstrip(".,);]")
            if clean not in urls:
                urls.append(clean)

    if not urls:
        for m in GENERIC_URL_RE.findall(raw_text):
            clean = unescape(m).rstrip(".,);]")
            if any(d in clean.lower() for d, _ in PORTAL_DOMAINS) and "unsubscribe" not in clean.lower():
                if clean not in urls:
                    urls.append(clean)

    images = [unescape(u) for u in IMG_URL_RE.findall(raw_text) if "logo" not in u.lower() and "icon" not in u.lower()]

    # If multiple listing URLs in a digest email, try splitting context around each price/title block
    if len(urls) > 1:
        results = []
        chunks = re.split(r"(?=£\s*[0-9][0-9,]{2,4})", plain)
        for idx, url in enumerate(urls[:15]):
            chunk = chunks[idx + 1] if idx + 1 < len(chunks) else plain[:600]
            lines = [ln.strip() for ln in chunk.splitlines() if len(ln.strip()) > 4]
            title = lines[0][:120] if lines else (subject or f"Anuncio en {portal}")
            results.append(
                {
                    "title": title,
                    "portal": detect_portal(url) if detect_portal(url) != "Manual" else portal,
                    "url": url,
                    "image_url": images[idx] if idx < len(images) else "",
                    "description": " ".join(lines[:8])[:1200],
                }
            )
        return results

    # Single listing parse
    lines = [ln.strip() for ln in plain.splitlines() if len(ln.strip()) > 3]
    title = subject.strip() if subject and len(subject.strip()) > 8 else (lines[0][:120] if lines else "Nuevo piso detectado")
    return [
        {
            "title": title,
            "portal": portal,
            "url": urls[0] if urls else "",
            "image_url": images[0] if images else "",
            "description": plain[:2000],
        }
    ]


def _decode_header_str(val: Optional[str]) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(text))
    return "".join(out)


def _extract_email_body(msg: email.message.Message) -> str:
    html_part = ""
    text_part = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/html":
                html_part += "\n" + decoded
            elif ctype == "text/plain":
                text_part += "\n" + decoded
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if msg.get_content_type() == "text/html":
                html_part = decoded
            else:
                text_part = decoded
    return html_part or text_part


def ingest_candidates(db: RadarDB, candidates: List[dict], source: str = "manual") -> Dict:
    settings = db.get_settings()
    added = 0
    important_sent = 0
    important_found = 0
    items = []

    for cand in candidates:
        res = db.upsert_listing(cand, is_demo=False)
        listing = res["listing"]
        items.append(listing)
        if res["created"]:
            added += 1
            if listing["is_important"] and not listing["is_rejected"]:
                important_found += 1
                ok, _ = send_important_email(listing, settings)
                if ok:
                    db.mark_email_sent(listing["id"])
                    important_sent += 1

    msg = f"{len(candidates)} revisados · {added} nuevos · {important_found} importantes ({important_sent} emails enviados)"
    db.log_sync(source, len(candidates), added, important_found, msg)
    return {
        "checked": len(candidates),
        "added": added,
        "important_found": important_found,
        "important_sent": important_sent,
        "message": msg,
        "listings": items,
    }


def sync_imap_alerts(db: RadarDB, max_emails: int = 25) -> Dict:
    """
    Connects to IMAP inbox, scans recent portal alert emails from Rightmove, Zoopla,
    OpenRent, OnTheMarket, and SpareRoom, parses & scores them, and sends email alerts
    ONLY for important gems.
    """
    settings = db.get_settings()
    if not settings.get("imap_enabled"):
        return {"ok": False, "message": "Sincronización IMAP desactivada. Actívala en Ajustes."}

    host = (settings.get("imap_host") or "imap.gmail.com").strip()
    user = (settings.get("imap_user") or "").strip()
    password = (settings.get("imap_password") or "").strip()
    folder = (settings.get("imap_folder") or "INBOX").strip()

    if not user or not password:
        return {"ok": False, "message": "Falta configurar usuario/contraseña de aplicación IMAP."}

    candidates: List[dict] = []
    try:
        mail = imaplib.IMAP4_SSL(host, 993)
        mail.login(user, password)
        mail.select(folder)
        status, data = mail.search(None, "UNSEEN")
        if status != "OK":
            status, data = mail.search(None, "ALL")

        ids = (data[0] or b"").split()
        recent_ids = ids[-max_emails:] if ids else []

        for eid in recent_ids:
            st, msg_data = mail.fetch(eid, "(RFC822)")
            if st != "OK" or not msg_data or not msg_data[0]:
                continue
            raw_bytes = msg_data[0][1]
            if not isinstance(raw_bytes, bytes):
                continue
            msg = email.message_from_bytes(raw_bytes)
            sender = _decode_header_str(msg.get("From"))
            subject = _decode_header_str(msg.get("Subject"))
            portal = detect_portal(f"{sender} {subject}")
            if portal == "Manual":
                continue  # Ignore non-property emails
            body = _extract_email_body(msg)
            parsed = parse_alert_blob(body, subject=subject, default_portal=portal)
            candidates.extend(parsed)

        mail.logout()
    except Exception as exc:
        err = f"Error conectando con IMAP ({host}): {exc}"
        db.log_sync("imap", 0, 0, 0, err)
        return {"ok": False, "message": err}

    summary = ingest_candidates(db, candidates, source="imap")
    summary["ok"] = True
    return summary
