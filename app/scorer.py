"""
Charm, value, and anti-junk scoring engine for Julio's Hackney flat hunt.
Rent-only budget: £1,400 pcm max (negotiable stretch up to £1,500 pcm).
Prefers 1-bedroom over studio (both welcome), strongly favors Hackney Core,
then Ring 1, then Ring 2, and rewards genuine architectural charm.
"""

import re
from typing import Dict, List, Optional, Tuple
from app.geo import resolve_location

MAX_TARGET_RENT = 1400
MAX_STRETCH_RENT = 1500

# Hard-reject patterns (junk / non-self-contained / non-long-term)
JUNK_PATTERNS: List[Tuple[str, str]] = [
    (r"\b(house\s*share|flat\s*share|flatshare|houseshare|room\s+to\s+rent|double\s+room|single\s+room|en-?suite\s+room|spare\s+room|room\s+in\s+a\s+shared)\b", "Habitación en piso compartido (no piso completo)"),
    (r"\b(shared\s+kitchen|shared\s+bathroom|shared\s+shower|shared\s+facilities|communal\s+kitchen)\b", "Cocina o baño compartido"),
    (r"\b(student\s+only|students\s+only|student\s+accommodation|halls\s+of\s+residence|pbso|pbsa)\b", "Solo para estudiantes"),
    (r"\b(short\s*let|short\s+term\s+let|holiday\s+let|nightly\s+rate|serviced\s+apartment|monday\s+to\s+friday|mon-?fri\s+only)\b", "Alquiler de corta estancia / Mon-Fri"),
    (r"\b(lodger|live-?in\s+landlord)\b", "Propietario viviendo dentro (lodger)"),
    (r"\b(retirement|over\s+55s?|over\s+60s?|sheltered\s+housing)\b", "Vivienda para mayores / retirement"),
    (r"\b(parking\s+space|garage\s+to\s+rent|storage\s+unit|office\s+space|commercial\s+unit|photography\s+studio\s+hire|per\s+hour|hourly\s+hire|desk\s+space|co-?working|rooms?\s+near\s+victoria\s+park|stoke-?on-?trent)\b", "No es vivienda residencial completa"),
]

# Positive charm signals (pattern, weight, human label)
CHARM_POSITIVES: List[Tuple[str, float, str]] = [
    (r"\b(victorian|edwardian|georgian|period\s+conversion|period\s+property|period\s+features|character\s+property)\b", 1.8, "Conversión de época / carácter"),
    (r"\b(high\s+ceilings?|tall\s+ceilings?|soaring\s+ceilings?|vaulted\s+ceiling)\b", 1.2, "Techos altos"),
    (r"\b(bay\s+window|sash\s+windows?|large\s+windows?|floor-?to-?ceiling\s+windows?|dual\s+aspect)\b", 1.1, "Ventanales / mucha luz"),
    (r"\b(wooden\s+floors?|wood\s+flooring|hardwood|parquet|original\s+floorboards?|floorboards?|oak\s+flooring|engineered\s+wood|suelo\s+de\s+madera|parqu[eé])\b", 0.9, "Suelo de madera / parqué"),
    (r"\b(exposed\s+brick|warehouse\s+conversion|loft\s+style|industrial\s+style|mezzanine)\b", 1.5, "Estilo loft / ladrillo visto"),
    (r"\b(private\s+garden|own\s+garden|garden\s+flat|rear\s+garden|courtyard\s+garden|patio\s+garden)\b", 1.5, "Jardín privado / patio"),
    (r"\b(communal\s+garden|shared\s+garden|balcony|juliet\s+balcony|roof\s+terrace|terrace)\b", 0.9, "Balcón / terraza / jardín"),
    (r"\b(fireplace|original\s+cornic|stained\s+glass|chimney\s+breast|bespoke)\b", 0.8, "Detalles originales con encanto"),
    (r"\b(bright|abundant\s+natural\s+light|sun-?drenched|south-?facing|west-?facing|light\s+and\s+airy)\b", 0.7, "Muy luminoso"),
    (r"\b(canal\s+view|overlooking\s+(the\s+)?park|park\s+view|tree-?lined|quiet\s+residential\s+street|conservation\s+area)\b", 1.0, "Calle tranquila / vistas parque o canal"),
    (r"\b(newly\s+refurbished|recently\s+renovated|stylish|charming|stunning|architect|designer|modern\s+kitchen)\b", 0.6, "Reformado con gusto"),
    (r"\b(separate\s+kitchen|eat-?in\s+kitchen|open-?plan\s+living|generous\s+size|spacious)\b", 0.6, "Buena distribución / amplitud"),
]

# Negative signals (penalties, not hard rejects)
CHARM_NEGATIVES: List[Tuple[str, float, str]] = [
    (r"\b(basement|lower\s+ground\s+floor)\b", -1.1, "Planta semisótano / lower ground"),
    (r"\b(compact|micro\s+studio|small\s+studio|cosy\s+studio|bedsits?|bedsit)\b", -1.2, "Espacio muy compacto"),
    (r"\b(above\s+(a\s+)?shop|above\s+commercial|main\s+road|high\s+road\s+frontage)\b", -0.8, "Sobre local comercial / calle ruidosa"),
    (r"\b(no\s+photos|photos\s+to\s+follow|awaiting\s+photos)\b", -1.5, "Sin fotos reales todavía"),
    (r"\b(in\s+need\s+of|dated|basic\s+studio|no\s+washing\s+machine)\b", -0.9, "Acabados básicos o anticuados"),
]


def normalize_price_pcm(price: Optional[float], text: str = "") -> Tuple[Optional[int], bool]:
    """
    Normalize price into monthly rent (£ pcm).
    Detects weekly rates (£pw / per week) and converts using * 52 / 12.
    Returns (price_pcm, was_weekly).
    """
    if price is not None and price > 0:
        # Heuristic: in London, rent under £550 is almost certainly weekly
        if price < 550 or re.search(r"(?:£|\bpound)\s*" + str(int(price)) + r"\s*(?:pw|p/w|per\s+week|weekly)", text, re.I):
            return int(round(price * 52 / 12)), True
        return int(round(price)), False

    # Extract from text if price not given
    m_pcm = re.search(r"£\s*([0-9][0-9,]{2,4})\s*(?:pcm|p/m|per\s+month|monthly)", text, re.I)
    if m_pcm:
        return int(m_pcm.group(1).replace(",", "")), False

    m_pw = re.search(r"£\s*([0-9]{2,3})\s*(?:pw|p/w|per\s+week|weekly)", text, re.I)
    if m_pw:
        pw = int(m_pw.group(1))
        return int(round(pw * 52 / 12)), True

    m_any = re.search(r"£\s*([0-9][0-9,]{2,4})", text)
    if m_any:
        val = int(m_any.group(1).replace(",", ""))
        if val < 550:
            return int(round(val * 52 / 12)), True
        return val, False

    return None, False


def detect_property_type(prop_type: str, title: str, description: str) -> str:
    combined = f"{prop_type} {title}".lower()
    desc_low = description.lower()
    if re.search(r"\b(1[\s-]*bed|one[\s-]*bed|1[\s-]*bedroom|one[\s-]*bedroom|1br)\b", combined):
        return "1-bed"
    if re.search(r"\bstudio\b", combined):
        return "studio"
    if re.search(r"\b(1[\s-]*bed|one[\s-]*bed|1[\s-]*bedroom|one[\s-]*bedroom|separate\s+double\s+bedroom)\b", desc_low):
        return "1-bed"
    if re.search(r"\bstudio\b", desc_low):
        return "studio"
    return "1-bed" if "flat" in combined or "apartment" in combined else "studio"


def extract_area_sqm(text: str) -> Optional[float]:
    """
    Extract real floor area in square metres (m²) from listing text/features.
    Converts UK sq ft -> m² (× 0.092903). Returns None if not stated (never invents).
    """
    if not text:
        return None
    # Prefer explicit square metres first
    m_sqm = re.search(
        r"\b([1-9][0-9]{1,2}(?:[.,][0-9]{1,2})?)\s*(?:m2|m²|sq\.?\s*m(?:et(?:re|er)s?)?|square\s*met(?:re|er)s?)\b",
        text,
        re.IGNORECASE,
    )
    if m_sqm:
        val = float(m_sqm.group(1).replace(",", "."))
        if 12.0 <= val <= 250.0:
            return round(val, 1)

    # Otherwise convert sq ft -> m²
    m_sqft = re.search(
        r"\b([1-9][0-9]{2,3}(?:,[0-9]{3})?(?:\.[0-9]{1,2})?)\s*(?:sq\.?\s*ft\.?|sqft|square\s*feet|square\s*foot)\b",
        text,
        re.IGNORECASE,
    )
    if m_sqft:
        sqft = float(m_sqft.group(1).replace(",", ""))
        sqm = round(sqft * 0.092903, 1)
        if 12.0 <= sqm <= 250.0:
            return sqm
    return None


def detect_bills_included(text: str) -> bool:
    return bool(re.search(r"\b(all\s+bills\s+included|bills\s+included|inclusive\s+of\s+bills|including\s+bills|utility\s+bills\s+included)\b", text, re.I))


def build_tenant_message(title: str, area: str, price_pcm: Optional[int], prop_type: str, negotiable: bool) -> str:
    offer_line = (
        f"I saw the listing at £{price_pcm:,} pcm and would be keen to view as soon as possible (with a view to making a strong, prompt offer around £1,400 pcm for a quick, hassle-free move-in)."
        if negotiable and price_pcm
        else "I am ready to move forward quickly and can view at your earliest convenience."
    )
    return (
        f"Hi there,\n\n"
        f"I've just seen your {prop_type} in {area} ({title}) and I'm very interested. "
        f"I'm a reliable, full-time professional living in London (non-smoker, no pets, clean & respectful), "
        f"with full references, proof of income and deposit ready to go.\n\n"
        f"{offer_line}\n\n"
        f"Could you please let me know when you have viewing slots available?\n\n"
        f"Best regards,\nJulio"
    )


def score_listing(data: dict) -> dict:
    """
    Evaluate a raw listing dict and return enriched scoring, ring, flags,
    pros/cons, importance flag (for email alerts), and copy-ready message.
    """
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip()
    area_text = (data.get("area") or "").strip()
    postcode = (data.get("postcode") or "").strip()
    portal = (data.get("portal") or "Manual").strip()
    raw_text = f"{title} {description}"

    price_pcm, was_weekly = normalize_price_pcm(data.get("price_pcm"), raw_text)
    prop_type = detect_property_type(data.get("property_type") or "", title, description)
    bills_inc = bool(data.get("bills_included")) or detect_bills_included(raw_text)

    geo = resolve_location(
        area_text=area_text,
        postcode=postcode,
        title=title,
        description=description,
        lat=data.get("lat"),
        lon=data.get("lon"),
    )

    # 1. Anti-junk hard check
    reject_reasons: List[str] = []
    for pattern, reason in JUNK_PATTERNS:
        if re.search(pattern, raw_text, re.IGNORECASE):
            reject_reasons.append(reason)

    if price_pcm is not None and price_pcm > MAX_STRETCH_RENT:
        reject_reasons.append(f"Por encima del techo negociable (£{price_pcm:,} > £{MAX_STRETCH_RENT:,})")
    if price_pcm is not None and price_pcm < 650:
        reject_reasons.append(f"Precio sospechosamente bajo (£{price_pcm:,}/mes, posible habitación o fraude)")
    if geo["ring"] == 3:
        reject_reasons.append(f"Fuera de Hackney + Anillos 1 y 2 ({geo['distance_hackney_km']} km)")

    is_rejected = len(reject_reasons) > 0

    # 2. Charm score (0-10) with smooth diminishing returns above 7.5
    charm_raw = 4.2
    pros: List[str] = []
    cons: List[str] = []
    matched_tags: List[str] = []

    for pattern, weight, label in CHARM_POSITIVES:
        if re.search(pattern, raw_text, re.IGNORECASE):
            charm_raw += weight * 0.72
            pros.append(label)
            matched_tags.append(label)

    for pattern, penalty, label in CHARM_NEGATIVES:
        if re.search(pattern, raw_text, re.IGNORECASE):
            if "semisótano" in label and re.search(r"private\s+garden|patio|courtyard", raw_text, re.I):
                charm_raw += penalty * 0.4
                cons.append("Semisótano (pero con patio/jardín)")
            else:
                charm_raw += penalty
                cons.append(label)

    if not data.get("image_url"):
        charm_raw -= 0.2

    if charm_raw > 7.5:
        charm_raw = 7.5 + (charm_raw - 7.5) * 0.55

    charm_score = round(max(1.0, min(9.9, charm_raw)), 1)

    # 3. Value score (0-10) — rent-only budget max £1,400, 1-bed preferred over studio
    negotiable = False
    if price_pcm is None:
        value_score = 5.5
        cons.append("Precio no confirmado")
    else:
        if price_pcm <= 1200:
            value_score = 9.8
            pros.insert(0, f"Chollo de precio (£{price_pcm:,}/mes)")
        elif price_pcm <= 1325:
            value_score = 9.0
            pros.insert(0, f"Muy buen precio (£{price_pcm:,}/mes)")
        elif price_pcm <= MAX_TARGET_RENT:
            value_score = 8.0
        elif price_pcm <= MAX_STRETCH_RENT:
            value_score = 6.3
            negotiable = True
            cons.insert(0, f"£{price_pcm:,}/mes (negociar a £1,400)")
        else:
            value_score = 2.0

        # 1-bed vs studio preference
        if prop_type == "1-bed":
            value_score = min(10.0, value_score + 0.8)
            pros.insert(0, "1-Bedroom completo")
        else:
            value_score = max(1.0, value_score - 0.5)
            cons.append("Es studio (1-bed es ideal)")

        # Bonus if bills are included on top of rent-only budget!
        if bills_inc:
            value_score = min(10.0, value_score + 0.9)
            pros.insert(0, "Incluye gastos (ahorro ~£220/mes)")

    value_score = round(max(1.0, min(10.0, value_score)), 1)
    location_score = geo["location_score"]

    # 4. Weighted total score: strongly favors Hackney + Charm + Value
    # Weights: Location 38% (heavily favors Hackney Core), Charm 34%, Value/Type 28%
    total_score = round(
        location_score * 0.38 + charm_score * 0.34 + value_score * 0.28,
        1,
    )

    if geo["ring"] == 0:
        pros.insert(0, f"En pleno {geo['area']} (Hackney Core)")
    elif geo["ring"] == 1:
        pros.append(f"Anillo 1: {geo['area']} ({geo['distance_hackney_km']} km de Hackney)")
    elif geo["ring"] == 2:
        cons.append(f"Anillo 2: {geo['area']} ({geo['distance_hackney_km']} km de Hackney)")

    if portal.lower() == "openrent":
        pros.append("Particular directo (OpenRent)")

    # Deduplicate pros/cons while keeping order
    pros = list(dict.fromkeys(pros))[:4]
    cons = list(dict.fromkeys(cons))[:3]

    # 5. Importance threshold for Email Alerts ("solo si es importante")
    is_important = False
    important_reason = ""
    if not is_rejected:
        if total_score >= 7.5:
            is_important = True
            important_reason = f"Joya detectada (Score {total_score}/10)"
        elif geo["ring"] == 0 and prop_type == "1-bed" and price_pcm is not None and price_pcm <= MAX_TARGET_RENT and charm_score >= 4.5:
            is_important = True
            important_reason = f"1-Bed en Hackney Core dentro de presupuesto (£{price_pcm:,})"
        elif geo["ring"] <= 1 and charm_score >= 6.8 and price_pcm is not None and price_pcm <= MAX_TARGET_RENT:
            is_important = True
            important_reason = f"Encanto destacado ({charm_score}/10) cerca de Hackney"

    summary = (
        f"{'1-Bed' if prop_type == '1-bed' else 'Studio'} en {geo['area']} ({geo['ring_label']}). "
        f"{geo['vibe']}."
    )

    return {
        "price_pcm": price_pcm,
        "was_weekly": was_weekly,
        "negotiable": negotiable,
        "property_type": prop_type,
        "bills_included": bills_inc,
        "area": geo["area"],
        "postcode": geo["postcode"],
        "lat": geo["lat"],
        "lon": geo["lon"],
        "ring": geo["ring"],
        "ring_label": geo["ring_label"],
        "distance_hackney_km": geo["distance_hackney_km"],
        "location_score": location_score,
        "charm_score": charm_score,
        "value_score": value_score,
        "total_score": total_score,
        "is_rejected": is_rejected,
        "reject_reason": "; ".join(reject_reasons),
        "is_important": is_important,
        "important_reason": important_reason,
        "pros": pros,
        "cons": cons,
        "tags": matched_tags[:6],
        "summary": summary,
        "suggested_message": build_tenant_message(
            title=title or f"{prop_type} flat",
            area=geo["area"],
            price_pcm=price_pcm,
            prop_type=prop_type,
            negotiable=negotiable,
        ),
    }
