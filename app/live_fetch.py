"""
Live property fetcher for Julio Juan busca piso.
Pulls real, active 1-bed, studio & creative/warehouse rental listings in Hackney
+ Rings 1 & 2 from 5 live-accessible UK sources (Python stdlib only):
  1. Rightmove
  2. OnTheMarket
  3. SpareRoom (Whole Flats / Studios)
  4. London Live Work (Warehouses / Creative Studios)
  5. Gumtree Hackney (Direct landlords / Off-portal)
"""

from html import unescape
import json
import re
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

RIGHTMOVE_URL = (
    "https://www.rightmove.co.uk/property-to-rent/find.html"
    "?searchLocation=Hackney&useLocationIdentifier=true"
    "&locationIdentifier=REGION%5E87508&radius=3.0"
    "&maxPrice=1500&maxBedrooms=1&propertyTypes=flat"
    "&dontShow=houseShare%2Cretirement%2Cstudent&sortType=6"
)

RIGHTMOVE_STUDIO_URL = (
    "https://www.rightmove.co.uk/property-to-rent/find.html"
    "?searchLocation=Hackney&useLocationIdentifier=true"
    "&locationIdentifier=REGION%5E87508&radius=3.0"
    "&maxPrice=1500&minBedrooms=0&maxBedrooms=0&propertyTypes=flat"
    "&dontShow=houseShare%2Cretirement%2Cstudent&sortType=6"
)

ONTHEMARKET_URL = (
    "https://www.onthemarket.com/to-rent/flats-apartments/hackney/"
    "?max-bedrooms=1&max-price=1500&radius=3.0&shared=false&student=false&sort-field=update_date"
)

SPAREROOM_URL = (
    "https://www.spareroom.co.uk/flatshare/"
    "?search_id=&mode=list&flatshare_type=offered&search=Hackney"
    "&miles_from_max=3&max_rent=1500&per=pcm&showme_1beds=Y"
)

LONDON_LIVE_WORK_URL = "https://www.londonlivework.co.uk/"

GUMTREE_HACKNEY_URL = "https://www.gumtree.com/property-to-rent/london/hackney?max_price=1500"


def _fetch_html(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-GB,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _extract_next_data(html: str) -> Optional[dict]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def _clean_text(raw: str) -> str:
    txt = re.sub(r"<style[^>]*>.*?</style>|<script[^>]*>.*?</script>", " ", raw or "", flags=re.I | re.S)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _parse_pcm_from_str(price_text: str) -> Optional[int]:
    if not price_text:
        return None
    text = unescape(price_text)
    m_pcm = re.search(r"£\s*([0-9][0-9,]{2,4})\s*(?:pcm|pm|p/m|per\s*month|/month)", text, re.I)
    if m_pcm:
        return int(m_pcm.group(1).replace(",", ""))
    m_pw = re.search(r"£\s*([0-9][0-9,]{1,4})\s*(?:pw|p/w|per\s*week|/week)", text, re.I)
    if m_pw:
        return int(round(int(m_pw.group(1).replace(",", "")) * 52 / 12))
    m_any = re.search(r"£\s*([0-9][0-9,]{2,4})", text)
    if m_any:
        val = int(m_any.group(1).replace(",", ""))
        return int(round(val * 52 / 12)) if val < 550 else val
    return None


def fetch_rightmove_listings(max_pages: int = 2) -> Tuple[List[dict], Optional[str]]:
    """Fetch active flats & studios from Rightmove Hackney + 3 mile radius."""
    results: List[dict] = []
    seen_ids = set()
    urls = [RIGHTMOVE_URL, RIGHTMOVE_STUDIO_URL]
    if max_pages >= 2:
        urls.append(RIGHTMOVE_URL + "&index=24")

    last_err = None
    for url in urls:
        try:
            html = _fetch_html(url)
            data = _extract_next_data(html)
            if not data:
                continue
            props = (
                data.get("props", {})
                .get("pageProps", {})
                .get("searchResults", {})
                .get("properties", [])
            )
            for p in props:
                pid = str(p.get("id") or "")
                if not pid or pid in seen_ids:
                    continue
                seen_ids.add(pid)

                price_obj = p.get("price") or {}
                price_amt = price_obj.get("amount")
                freq = (price_obj.get("frequency") or "monthly").lower()
                if price_amt and freq == "weekly":
                    price_pcm = int(round(float(price_amt) * 52 / 12))
                elif price_amt:
                    price_pcm = int(round(float(price_amt)))
                else:
                    dp = (price_obj.get("displayPrices") or [{}])[0].get("displayPrice", "")
                    price_pcm = _parse_pcm_from_str(dp)

                beds = p.get("bedrooms")
                prop_type = "studio" if beds == 0 else "1-bed"
                sub_type = (p.get("propertySubType") or "Flat").strip()
                address = (p.get("displayAddress") or "Hackney, London").strip()
                summary = (p.get("summary") or "").strip()
                loc = p.get("location") or {}
                lat = loc.get("latitude")
                lon = loc.get("longitude")

                rel_url = p.get("propertyUrl") or f"/properties/{pid}"
                full_url = f"https://www.rightmove.co.uk{rel_url.split('#')[0]}" if rel_url.startswith("/") else rel_url

                imgs = (p.get("propertyImages") or {}).get("images") or []
                img_url = ""
                for im in imgs:
                    src = im.get("srcUrl") or ""
                    if src and "epc" not in src.lower():
                        img_url = src
                        break

                added = (p.get("addedOrReduced") or "").strip()
                kfs = [str(k).strip() for k in (p.get("keyFeatures") or []) if k]
                kf_str = " · ".join(kfs)
                desc_parts = [x for x in [summary, kf_str, f"({added})" if added else ""] if x]
                title_prefix = "Studio" if beds == 0 else f"1-Bed {sub_type}"
                title = f"{title_prefix} — {address}"
                desc = " ".join(desc_parts)

                results.append(
                    {
                        "title": title,
                        "portal": "Rightmove",
                        "url": full_url,
                        "image_url": img_url,
                        "description": desc,
                        "price_pcm": price_pcm,
                        "property_type": prop_type,
                        "area": address,
                        "lat": float(lat) if lat is not None else None,
                        "lon": float(lon) if lon is not None else None,
                    }
                )
        except Exception as exc:
            last_err = f"Rightmove: {exc}"

    return results, last_err if not results else None


def fetch_onthemarket_listings() -> Tuple[List[dict], Optional[str]]:
    """Fetch active flats & studios from OnTheMarket Hackney + 3 mile radius."""
    results: List[dict] = []
    try:
        html = _fetch_html(ONTHEMARKET_URL)
        data = _extract_next_data(html)
        if not data:
            return [], "OnTheMarket: no se encontró __NEXT_DATA__"
        html_sizes: Dict[str, str] = {}
        for m in re.finditer(r'href="/details/(\d+)/"(.{0,2500}?)([0-9][0-9,]{1,4})\s*sq\s*ft\s*floor\s*area', html, re.I | re.S):
            lid, _, sqft = m.group(1), m.group(2), m.group(3)
            if lid not in html_sizes:
                html_sizes[lid] = f"{sqft} sq ft"

        props = (
            data.get("props", {})
            .get("pageProps", {})
            .get("initialReduxState", {})
            .get("results", {})
            .get("list", [])
        )
        for p in props:
            pid = str(p.get("id") or "")
            if not pid:
                continue
            price_pcm = _parse_pcm_from_str(p.get("price") or p.get("short-price") or "")
            beds = p.get("bedrooms")
            prop_type = "studio" if beds == 0 else "1-bed"
            ptitle = (p.get("property-title") or f"{prop_type} flat to rent").strip()
            address = (p.get("address") or "London").strip()
            title = f"{ptitle} — {address}"

            loc = p.get("location") or {}
            lat = loc.get("lat")
            lon = loc.get("lon")

            rel_url = p.get("details-url") or f"/details/{pid}/"
            full_url = f"https://www.onthemarket.com{rel_url}" if rel_url.startswith("/") else rel_url

            img_url = ""
            cover = p.get("cover-image") or {}
            if isinstance(cover, dict) and cover.get("default"):
                img_url = cover["default"]
            if not img_url:
                for im in p.get("images") or []:
                    d = im.get("default") or ""
                    if d and "epc" not in d.lower():
                        img_url = d
                        break

            feats = p.get("features") or []
            feat_str = ". ".join(str(f).strip() for f in feats if f)
            days = (p.get("days-since-added-reduced") or "").strip()
            agent_name = (p.get("agent") or {}).get("name") or ""
            size_str = html_sizes.get(pid, "")
            desc_parts = [x for x in [size_str, feat_str, days, f"Agencia: {agent_name}" if agent_name else ""] if x]

            results.append(
                {
                    "title": title,
                    "portal": "OnTheMarket",
                    "url": full_url,
                    "image_url": img_url,
                    "description": " · ".join(desc_parts),
                    "price_pcm": price_pcm,
                    "property_type": prop_type,
                    "area": address,
                    "lat": float(lat) if lat is not None else None,
                    "lon": float(lon) if lon is not None else None,
                }
            )
        return results, None
    except Exception as exc:
        return [], f"OnTheMarket: {exc}"


def fetch_spareroom_listings() -> Tuple[List[dict], Optional[str]]:
    """Fetch active 1-beds & studios from SpareRoom Hackney + 3 mile radius."""
    results: List[dict] = []
    try:
        html = _fetch_html(SPAREROOM_URL)
        cards = re.findall(r'<li[^>]*class="[^"]*listing-result[^"]*"[^>]*>(.*?)</li>', html, re.S)
        for c in cards:
            m_url = re.search(r'href="([^"]*flatshare_detail\.pl\?[^"]+)"', c)
            if not m_url:
                continue
            rel = unescape(m_url.group(1)).split("?listing_click=")[0]
            m_id = re.search(r"flatshare_id=(\d+)", rel)
            full_url = f"https://www.spareroom.co.uk/flatshare/flatshare_detail.pl?flatshare_id={m_id.group(1)}" if m_id else f"https://www.spareroom.co.uk{rel}"

            m_title = re.search(r'<h2[^>]*>(.*?)</h2>', c, re.S)
            title = _clean_text(m_title.group(1)) if m_title else "1-Bed / Studio — Hackney"

            text = _clean_text(c)
            price_pcm = _parse_pcm_from_str(text)

            m_loc = re.search(r'class="[^"]*listingLocation[^"]*"[^>]*>(.*?)<', c, re.S | re.I)
            area = _clean_text(m_loc.group(1)) if m_loc else ""
            # Skip featured out-of-London ads (e.g., Stoke-On-Trent ST1)
            if not area or not re.search(r"\b([ENW][0-9]{1,2}|hackney|dalston|clapton|stoke newington|homerton|leyton|walthamstow|bow|bethnal|finsbury|harringay|tottenham|stratford|forest gate|islington|hoxton|shoreditch|highbury|canonbury)\b", f"{area} {text}", re.I):
                continue
            if re.search(r"\b(stoke-on-trent|manchester|birmingham|leeds|bristol|liverpool|sheffield|nottingham|glasgow|edinburgh|st1|m1|b1|ls1)\b", f"{area} {text}", re.I):
                continue

            m_img = re.search(r'src="(https://photos\d*\.spareroom\.co\.uk/images/flatshare/listings/[^"]+)"', c)
            img_url = m_img.group(1) if m_img else ""

            prop_type = "studio" if "studio" in f"{title} {text}".lower() else "1-bed"

            results.append(
                {
                    "title": f"{title} — {area}" if area.lower() not in title.lower() else title,
                    "portal": "SpareRoom",
                    "url": full_url,
                    "image_url": img_url,
                    "description": text[:900],
                    "price_pcm": price_pcm,
                    "property_type": prop_type,
                    "area": area,
                }
            )
        return results, None
    except Exception as exc:
        return [], f"SpareRoom: {exc}"


def fetch_london_live_work_listings() -> Tuple[List[dict], Optional[str]]:
    """Fetch creative warehouse / live-work / art studio listings from London Live Work."""
    results: List[dict] = []
    seen = set()
    try:
        html = _fetch_html(LONDON_LIVE_WORK_URL)
        articles = re.findall(r"<article[^>]*>(.*?)</article>", html, re.S)
        for a in articles:
            m_url = re.search(r'href="(https://londonlivework\.co\.uk/property/[^"]+)"', a)
            if not m_url:
                continue
            full_url = m_url.group(1)
            if full_url in seen:
                continue
            seen.add(full_url)

            m_title = re.search(r"<h[23][^>]*>(.*?)</h[23]>", a, re.S)
            text = _clean_text(a)
            title = _clean_text(m_title.group(1)) if m_title else text[:90]
            price_pcm = _parse_pcm_from_str(text)

            m_img = re.search(r'src="(https://londonlivework\.co\.uk/wp-content/uploads/[^"]+)"', a)
            img_url = m_img.group(1) if m_img else ""

            # Extract real title and filter out pure hourly photo studios / office-only desks
            if re.search(r"\b(per\s+hour|hourly|photography\s+studio\s+hire|film\s+shoot|event\s+space|office\s+only|desk\s+space)\b", f"{title} {text}", re.I):
                continue
            # Also exclude tiny pure artist desks with no price or < £650 pcm
            if price_pcm is None or price_pcm < 650:
                continue
            m_sqft = re.search(r"([0-9][0-9,]{1,4})\s*(?:sq\.?\s*ft|ft²|ft&sup2;)", a, re.I)
            desc = f"{m_sqft.group(1)} sq ft · Warehouse / creative studio. {text[:800]}" if m_sqft else f"Warehouse / creative studio. {text[:800]}"

            # Try to detect area from title/url
            area = ""
            for kw in ("Hackney Wick", "Fish Island", "Hackney", "Leyton", "Seven Sisters", "Manor House", "Homerton", "Clapton", "Dalston", "Walthamstow", "Tottenham"):
                if kw.lower() in f"{title} {full_url.replace('-', ' ')}".lower():
                    area = kw
                    break

            results.append(
                {
                    "title": title,
                    "portal": "London Live Work",
                    "url": full_url,
                    "image_url": img_url,
                    "description": desc,
                    "price_pcm": price_pcm,
                    "property_type": "studio",
                    "area": area or "East London",
                }
            )
        return results, None
    except Exception as exc:
        return [], f"London Live Work: {exc}"


def fetch_gumtree_hackney_listings() -> Tuple[List[dict], Optional[str]]:
    """Fetch direct-from-landlord & niche listings from Gumtree Hackney."""
    results: List[dict] = []
    seen = set()
    try:
        html = _fetch_html(GUMTREE_HACKNEY_URL)
        blocks = re.findall(r'<a[^>]*href="(/p/[^"]+)"[^>]*>(.*?)</a>', html, re.S)
        for rel, b in blocks:
            full_url = f"https://www.gumtree.com{rel}"
            if full_url in seen:
                continue
            seen.add(full_url)

            txt = _clean_text(b)
            if len(txt) < 12:
                continue
            # Strip leading image counter like "1/ 20 "
            txt_clean = re.sub(r"^\d+\s*/\s*\d+\s*", "", txt).strip()
            title = txt_clean.split("Agency")[0].split("Private")[0].strip()[:140] or txt_clean[:120]
            price_pcm = _parse_pcm_from_str(txt_clean)

            m_img = re.search(r'(?:src|data-src)="(https://img\.gumtree\.com/[^"]+)"', b)
            img_url = m_img.group(1) if m_img else ""

            prop_type = "studio" if "studio" in title.lower() else "1-bed"
            results.append(
                {
                    "title": title,
                    "portal": "Gumtree",
                    "url": full_url,
                    "image_url": img_url,
                    "description": txt_clean[:900],
                    "price_pcm": price_pcm,
                    "property_type": prop_type,
                    "area": "Hackney",
                }
            )
        return results, None
    except Exception as exc:
        return [], f"Gumtree: {exc}"


def fetch_all_live_listings() -> Dict:
    """Fetch from all 5 live-accessible UK portals (mainstream + niche/alternative)."""
    rm_items, rm_err = fetch_rightmove_listings()
    otm_items, otm_err = fetch_onthemarket_listings()
    sr_items, sr_err = fetch_spareroom_listings()
    llw_items, llw_err = fetch_london_live_work_listings()
    gum_items, gum_err = fetch_gumtree_hackney_listings()

    errors = [e for e in (rm_err, otm_err, sr_err, llw_err, gum_err) if e]
    combined = rm_items + otm_items + sr_items + llw_items + gum_items
    return {
        "candidates": combined,
        "rightmove_count": len(rm_items),
        "onthemarket_count": len(otm_items),
        "spareroom_count": len(sr_items),
        "llw_count": len(llw_items),
        "gumtree_count": len(gum_items),
        "errors": errors,
    }
