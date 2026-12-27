"""
Live property fetcher for Julio Juan busca piso.
Pulls real, active 1-bed & studio rental listings in Hackney + Rings 1 & 2
directly from Rightmove and OnTheMarket using Python stdlib only.
"""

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


def _parse_pcm_from_str(price_text: str) -> Optional[int]:
    if not price_text:
        return None
    m_pcm = re.search(r"£\s*([0-9][0-9,]{2,4})\s*pcm", price_text, re.I)
    if m_pcm:
        return int(m_pcm.group(1).replace(",", ""))
    m_pw = re.search(r"£\s*([0-9]{2,3})\s*pw", price_text, re.I)
    if m_pw:
        return int(round(int(m_pw.group(1)) * 52 / 12))
    m_any = re.search(r"£\s*([0-9][0-9,]{2,4})", price_text)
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

                # Skip featured/inactive or non-standard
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
                # Some Rightmove listings put "484 Sq Ft - 44.9 Sq M" inside keyFeatures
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
        # Extract real floor area ("656 sq ft floor area") from HTML cards keyed by listing ID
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


def fetch_all_live_listings() -> Dict:
    """Fetch from all live-accessible UK portals (Rightmove + OnTheMarket)."""
    rm_items, rm_err = fetch_rightmove_listings()
    otm_items, otm_err = fetch_onthemarket_listings()
    errors = [e for e in (rm_err, otm_err) if e]
    combined = rm_items + otm_items
    return {
        "candidates": combined,
        "rightmove_count": len(rm_items),
        "onthemarket_count": len(otm_items),
        "errors": errors,
    }
