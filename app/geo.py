"""
Geographic ring classification and location scoring for Hackney Radar.
Favors Hackney Core (Ring 0) strongly, followed by Ring 1 and Ring 2.
"""

import math
import re
from typing import Dict, Optional, Tuple

# Reference anchor: Hackney Central / London Fields centroid
HACKNEY_ANCHOR = (51.5450, -0.0565)

# Samer's pinned location (4a Kenninghall Rd, Clapton E5)
SAMER_LOCATION = {
    "name": "Samer",
    "address": "4a Kenninghall Rd, E5",
    "lat": 51.5584252,
    "lon": -0.0634251,
    "url": "https://maps.app.goo.gl/zCFeZ2Jiov8o7Mnp9",
}

# Known areas with coordinates, ring (0=Hackney Core, 1=Anillo 1, 2=Anillo 2),
# base location score (0-10), and short character vibe note.
AREAS: Dict[str, dict] = {
    # RING 0 — HACKNEY CORE (maximum preference)
    "hackney central": {"lat": 51.5470, "lon": -0.0553, "ring": 0, "score": 10.0, "postcode": "E8", "vibe": "Corazón de Hackney"},
    "london fields": {"lat": 51.5413, "lon": -0.0580, "ring": 0, "score": 10.0, "postcode": "E8", "vibe": "Parque + Broadway Market"},
    "dalston": {"lat": 51.5465, "lon": -0.0750, "ring": 0, "score": 9.8, "postcode": "E8", "vibe": "Vida cultural y Overground"},
    "stoke newington": {"lat": 51.5618, "lon": -0.0736, "ring": 0, "score": 9.9, "postcode": "N16", "vibe": "Church St, encanto victoriano"},
    "hackney downs": {"lat": 51.5488, "lon": -0.0601, "ring": 0, "score": 9.7, "postcode": "E5", "vibe": "Parque y tren directo"},
    "lower clapton": {"lat": 51.5535, "lon": -0.0510, "ring": 0, "score": 9.6, "postcode": "E5", "vibe": "Chatsworth Rd, cafés y carácter"},
    "clapton": {"lat": 51.5580, "lon": -0.0540, "ring": 0, "score": 9.4, "postcode": "E5", "vibe": "Muy Hackney, canal y parques"},
    "victoria park": {"lat": 51.5365, "lon": -0.0390, "ring": 0, "score": 9.8, "postcode": "E9", "vibe": "Junto al parque, calles preciosas"},
    "homerton": {"lat": 51.5469, "lon": -0.0424, "ring": 0, "score": 9.2, "postcode": "E9", "vibe": "Dentro de Hackney, bien conectado"},
    "de beauvoir": {"lat": 51.5415, "lon": -0.0825, "ring": 0, "score": 9.8, "postcode": "N1", "vibe": "Arquitectura espectacular"},
    "haggerston": {"lat": 51.5385, "lon": -0.0755, "ring": 0, "score": 9.6, "postcode": "E8", "vibe": "Regent's Canal y ambiente joven"},
    "broadway market": {"lat": 51.5364, "lon": -0.0616, "ring": 0, "score": 9.9, "postcode": "E8", "vibe": "Icono de Hackney y London Fields"},
    "chatsworth road": {"lat": 51.5547, "lon": -0.0504, "ring": 0, "score": 9.7, "postcode": "E5", "vibe": "Cafés, mercado y carácter local"},
    "shacklewell": {"lat": 51.5525, "lon": -0.0695, "ring": 0, "score": 9.6, "postcode": "E8", "vibe": "Entre Dalston y Stoke Newington"},
    "queensbridge": {"lat": 51.5404, "lon": -0.0672, "ring": 0, "score": 9.7, "postcode": "E8", "vibe": "Junto a London Fields y el canal"},
    "rectory road": {"lat": 51.5588, "lon": -0.0679, "ring": 0, "score": 9.6, "postcode": "N16", "vibe": "A un paso de Samer y Stokey"},
    "cambridge heath": {"lat": 51.5320, "lon": -0.0575, "ring": 0, "score": 9.3, "postcode": "E2", "vibe": "Regent's Canal y Broadway Market"},
    "hackney": {"lat": 51.5450, "lon": -0.0553, "ring": 0, "score": 9.6, "postcode": "E8", "vibe": "Hackney"},

    # RING 1 — ANILLO 1 (pegado a Hackney, 10–15 min)
    "hackney wick": {"lat": 51.5432, "lon": -0.0247, "ring": 1, "score": 8.8, "postcode": "E9", "vibe": "Lofts, canal y escena creativa"},
    "fish island": {"lat": 51.5387, "lon": -0.0226, "ring": 1, "score": 8.8, "postcode": "E3", "vibe": "Warehouses creativos y estudios"},
    "shoreditch": {"lat": 51.5245, "lon": -0.0785, "ring": 1, "score": 8.9, "postcode": "E1", "vibe": "Diseño, lofts y vida cultural"},
    "hoxton": {"lat": 51.5318, "lon": -0.0802, "ring": 1, "score": 9.0, "postcode": "N1", "vibe": "Canal, galerías y buen ambiente"},
    "islington": {"lat": 51.5380, "lon": -0.1025, "ring": 1, "score": 8.9, "postcode": "N1", "vibe": "Arquitectura georgiana y cafés"},
    "lea bridge": {"lat": 51.5662, "lon": -0.0365, "ring": 1, "score": 8.4, "postcode": "E10", "vibe": "Junto a los marshes y Clapton"},
    "spitalfields": {"lat": 51.5194, "lon": -0.0754, "ring": 1, "score": 8.5, "postcode": "E1", "vibe": "Brick Lane y edificios históricos"},
    "upper clapton": {"lat": 51.5655, "lon": -0.0585, "ring": 1, "score": 8.6, "postcode": "E5", "vibe": "Casas victorianas, cerca de Stokey"},
    "stamford hill": {"lat": 51.5745, "lon": -0.0760, "ring": 1, "score": 8.0, "postcode": "N16", "vibe": "Norte de N16, pisos amplios"},
    "manor house": {"lat": 51.5707, "lon": -0.0961, "ring": 1, "score": 8.3, "postcode": "N4", "vibe": "Piccadilly Line + Finsbury Park"},
    "finsbury park": {"lat": 51.5642, "lon": -0.1065, "ring": 1, "score": 8.4, "postcode": "N4", "vibe": "Excelente conexión y parque"},
    "leyton": {"lat": 51.5595, "lon": -0.0080, "ring": 1, "score": 8.7, "postcode": "E10", "vibe": "Francis Rd, gran valor y encanto"},
    "leytonstone": {"lat": 51.5683, "lon": 0.0083, "ring": 1, "score": 8.4, "postcode": "E11", "vibe": "Victoriano, Central Line, verde"},
    "bow": {"lat": 51.5295, "lon": -0.0255, "ring": 1, "score": 8.3, "postcode": "E3", "vibe": "Cerca de Victoria Park y canal"},
    "mile end": {"lat": 51.5252, "lon": -0.0332, "ring": 1, "score": 8.2, "postcode": "E3", "vibe": "Central Line + parque y canal"},
    "bethnal green": {"lat": 51.5273, "lon": -0.0555, "ring": 1, "score": 8.7, "postcode": "E2", "vibe": "Pegado a London Fields/Victoria Park"},
    "canonbury": {"lat": 51.5482, "lon": -0.0920, "ring": 1, "score": 8.9, "postcode": "N1", "vibe": "Precioso y pegado a Dalston"},
    "newington green": {"lat": 51.5515, "lon": -0.0850, "ring": 1, "score": 9.1, "postcode": "N16", "vibe": "Muy cerca de Dalston y Stokey"},

    # RING 2 — ANILLO 2 (más metros y encanto real en 1-bed)
    "walthamstow": {"lat": 51.5830, "lon": -0.0195, "ring": 2, "score": 7.6, "postcode": "E17", "vibe": "Creativo, 10 min a Hackney Downs"},
    "walthamstow village": {"lat": 51.5835, "lon": -0.0132, "ring": 2, "score": 8.1, "postcode": "E17", "vibe": "Encanto de pueblo dentro de Londres"},
    "blackhorse road": {"lat": 51.5867, "lon": -0.0417, "ring": 2, "score": 7.4, "postcode": "E17", "vibe": "Wetlands + Victoria Line"},
    "tottenham hale": {"lat": 51.5882, "lon": -0.0598, "ring": 2, "score": 7.0, "postcode": "N17", "vibe": "Victoria Line + canal y marshes"},
    "harringay": {"lat": 51.5775, "lon": -0.1000, "ring": 2, "score": 7.5, "postcode": "N4", "vibe": "Harringay Ladder victoriano"},
    "green lanes": {"lat": 51.5790, "lon": -0.0990, "ring": 2, "score": 7.4, "postcode": "N4", "vibe": "Gastronomía y casas de época"},
    "seven sisters": {"lat": 51.5822, "lon": -0.0749, "ring": 2, "score": 7.1, "postcode": "N15", "vibe": "Victoria Line, conversiones amplias"},
    "south tottenham": {"lat": 51.5804, "lon": -0.0724, "ring": 2, "score": 7.2, "postcode": "N15", "vibe": "A un salto de Stamford Hill"},
    "tottenham": {"lat": 51.5900, "lon": -0.0720, "ring": 2, "score": 6.8, "postcode": "N17", "vibe": "Más espacio por menos precio"},
    "bruce grove": {"lat": 51.5940, "lon": -0.0703, "ring": 2, "score": 6.9, "postcode": "N17", "vibe": "Overground directo a Hackney Downs"},
    "forest gate": {"lat": 51.5494, "lon": 0.0243, "ring": 2, "score": 7.3, "postcode": "E7", "vibe": "Calles victorianas + Elizabeth Line"},
    "wanstead park": {"lat": 51.5518, "lon": 0.0264, "ring": 2, "score": 7.2, "postcode": "E7", "vibe": "Overground + zona verde"},
    "stratford": {"lat": 51.5416, "lon": -0.0033, "ring": 2, "score": 7.0, "postcode": "E15", "vibe": "Conexión total, cerca de Hackney Wick"},
    "highbury": {"lat": 51.5522, "lon": -0.1030, "ring": 2, "score": 8.0, "postcode": "N5", "vibe": "Muy bonito, cerca de Stokey"},
    "holloway": {"lat": 51.5565, "lon": -0.1155, "ring": 2, "score": 7.2, "postcode": "N7", "vibe": "Bien comunicado con el norte"},
}

POSTCODE_MAP: Dict[str, dict] = {
    "E8":  {"area": "Hackney Central", "lat": 51.5450, "lon": -0.0565, "ring": 0, "score": 9.8},
    "N16": {"area": "Stoke Newington", "lat": 51.5618, "lon": -0.0736, "ring": 0, "score": 9.6},
    "E5":  {"area": "Clapton", "lat": 51.5560, "lon": -0.0535, "ring": 0, "score": 9.3},
    "E9":  {"area": "Homerton / Victoria Park", "lat": 51.5435, "lon": -0.0390, "ring": 0, "score": 9.2},
    "E2":  {"area": "Bethnal Green", "lat": 51.5295, "lon": -0.0560, "ring": 1, "score": 8.6},
    "E10": {"area": "Leyton", "lat": 51.5595, "lon": -0.0080, "ring": 1, "score": 8.6},
    "E11": {"area": "Leytonstone", "lat": 51.5683, "lon": 0.0083, "ring": 1, "score": 8.3},
    "E3":  {"area": "Bow / Mile End", "lat": 51.5280, "lon": -0.0280, "ring": 1, "score": 8.2},
    "N4":  {"area": "Finsbury Park / Harringay", "lat": 51.5700, "lon": -0.1010, "ring": 1, "score": 8.1},
    "N1":  {"area": "De Beauvoir / Canonbury", "lat": 51.5440, "lon": -0.0860, "ring": 1, "score": 8.8},
    "E17": {"area": "Walthamstow", "lat": 51.5830, "lon": -0.0195, "ring": 2, "score": 7.6},
    "N15": {"area": "Seven Sisters / South Tottenham", "lat": 51.5820, "lon": -0.0740, "ring": 2, "score": 7.2},
    "N17": {"area": "Tottenham / Bruce Grove", "lat": 51.5920, "lon": -0.0710, "ring": 2, "score": 6.8},
    "E7":  {"area": "Forest Gate", "lat": 51.5494, "lon": 0.0243, "ring": 2, "score": 7.3},
    "E15": {"area": "Stratford", "lat": 51.5416, "lon": -0.0033, "ring": 2, "score": 7.0},
    "N5":  {"area": "Highbury", "lat": 51.5522, "lon": -0.1030, "ring": 2, "score": 7.9},
    "N7":  {"area": "Holloway", "lat": 51.5565, "lon": -0.1155, "ring": 2, "score": 7.2},
}

POSTCODE_RE = re.compile(r"\b([ENW][0-9]{1,2})\s*(?:[0-9][A-Z]{2})?\b", re.IGNORECASE)

RING_LABELS = {
    0: "Hackney Core",
    1: "Anillo 1",
    2: "Anillo 2",
    3: "Fuera de anillo",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def estimate_walk_to_samer(lat: Optional[float], lon: Optional[float]) -> Tuple[Optional[float], Optional[int]]:
    """
    Estimate street walking distance (km) and time (minutes) to Samer.
    Uses London street-grid detour factor (1.24x) and 4.8 km/h walking speed.
    """
    if lat is None or lon is None:
        return None, None
    straight_km = haversine_km(float(lat), float(lon), SAMER_LOCATION["lat"], SAMER_LOCATION["lon"])
    walk_km = round(straight_km * 1.24, 2)
    walk_mins = max(1, int(round((walk_km / 4.8) * 60)))
    return walk_km, walk_mins


def extract_postcode(text: str) -> Optional[str]:
    if not text:
        return None
    m = POSTCODE_RE.search(text.upper())
    if m:
        return m.group(1).upper()
    return None


def resolve_location(
    area_text: str = "",
    postcode: str = "",
    title: str = "",
    description: str = "",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> dict:
    """
    Resolve coordinates, ring (0, 1, 2, or 3), distance to Hackney Central,
    and Hackney-weighted location score (0-10).
    """
    # Prioritize explicit area_text -> title -> description so "10 mins to Hackney Downs"
    # in a Walthamstow description doesn't override the actual neighbourhood.
    search_tiers = [
        f"{area_text}".lower(),
        f"{title}".lower(),
        f"{description}".lower(),
    ]
    detected_pc = (postcode or "").strip().upper()
    if detected_pc:
        m = POSTCODE_RE.search(detected_pc)
        detected_pc = m.group(1).upper() if m else detected_pc.split()[0]
    else:
        detected_pc = extract_postcode(f"{area_text} {title} {description}") or ""

    matched_area = None
    matched_info = None
    sorted_areas = sorted(AREAS.keys(), key=len, reverse=True)
    for tier in search_tiers:
        if not tier.strip():
            continue
        for name in sorted_areas:
            if re.search(r"\b" + re.escape(name) + r"\b", tier):
                matched_area = name.title()
                matched_info = AREAS[name]
                break
        if matched_info:
            break

    if matched_info:
        rlat = lat if lat is not None else matched_info["lat"]
        rlon = lon if lon is not None else matched_info["lon"]
        ring = matched_info["ring"]
        loc_score = matched_info["score"]
        pc = detected_pc or matched_info["postcode"]
        vibe = matched_info["vibe"]
        area_label = matched_area
    elif detected_pc in POSTCODE_MAP:
        pc_info = POSTCODE_MAP[detected_pc]
        rlat = lat if lat is not None else pc_info["lat"]
        rlon = lon if lon is not None else pc_info["lon"]
        ring = pc_info["ring"]
        loc_score = pc_info["score"]
        pc = detected_pc
        vibe = f"Zona {detected_pc}"
        area_label = area_text.strip() or pc_info["area"]
    else:
        rlat = lat if lat is not None else HACKNEY_ANCHOR[0]
        rlon = lon if lon is not None else HACKNEY_ANCHOR[1]
        dist = haversine_km(rlat, rlon, HACKNEY_ANCHOR[0], HACKNEY_ANCHOR[1])
        if lat is not None and lon is not None:
            if dist <= 2.3:
                ring, loc_score = 0, max(9.0, round(10.0 - dist * 0.4, 1))
            elif dist <= 4.3:
                ring, loc_score = 1, max(7.8, round(9.0 - (dist - 2.3) * 0.6, 1))
            elif dist <= 6.8:
                ring, loc_score = 2, max(6.5, round(7.8 - (dist - 4.3) * 0.5, 1))
            else:
                ring, loc_score = 3, 4.0
        else:
            ring, loc_score = 2, 6.5
        pc = detected_pc or "E8?"
        vibe = "Ubicación estimada"
        area_label = area_text.strip() or "Londres Este/Norte"

    dist_km = round(haversine_km(rlat, rlon, HACKNEY_ANCHOR[0], HACKNEY_ANCHOR[1]), 2)
    return {
        "area": area_label,
        "postcode": pc,
        "lat": round(rlat, 5),
        "lon": round(rlon, 5),
        "ring": ring,
        "ring_label": RING_LABELS.get(ring, "Fuera de anillo"),
        "distance_hackney_km": dist_km,
        "location_score": round(loc_score, 1),
        "vibe": vibe,
    }


def get_portal_search_links(max_rent: int = 1450) -> list:
    """
    Pre-configured search links covering both major UK portals (for instant alerts)
    AND niche/alternative creative, warehouse, and architecture-led Hackney sources.
    """
    return [
        # ── Portales principales ──
        {
            "portal": "OpenRent",
            "category": "mainstream",
            "tag": "Prioridad #1 · Particulares",
            "description": "Trato directo con propietarios en Hackney + anillo (radio 4 millas, hasta £" + str(max_rent) + ", sin house shares).",
            "url": f"https://www.openrent.co.uk/properties-to-rent/hackney-london?term=Hackney,%20London&area=4&prices_max={max_rent}&bedrooms_min=0&bedrooms_max=1&isLive=true&acceptHouseShares=false",
        },
        {
            "portal": "Rightmove",
            "category": "mainstream",
            "tag": "Auto-sync en vivo · Volumen",
            "description": "Hackney + 3 millas (REGION^87508), 1-bed & studios, solo propiedades completas.",
            "url": f"https://www.rightmove.co.uk/property-to-rent/find.html?searchLocation=Hackney&useLocationIdentifier=true&locationIdentifier=REGION%5E87508&radius=3.0&maxPrice={max_rent}&maxBedrooms=1&propertyTypes=flat&dontShow=houseShare%2Cretirement%2Cstudent&sortType=6",
        },
        {
            "portal": "OnTheMarket",
            "category": "mainstream",
            "tag": "Auto-sync en vivo · 24h antes",
            "description": "Muchas agencias locales de East London publican aquí 24h antes que en Rightmove.",
            "url": f"https://www.onthemarket.com/to-rent/flats-apartments/hackney/?max-bedrooms=1&max-price={max_rent}&radius=3.0&shared=false&student=false&view=grid",
        },
        {
            "portal": "Zoopla",
            "category": "mainstream",
            "tag": "Alertas rápidas",
            "description": "Hackney + 3 millas, pisos y estudios hasta £" + str(max_rent) + "/mes excluyendo compartidos.",
            "url": f"https://www.zoopla.co.uk/to-rent/flats/hackney/?beds_max=1&price_frequency=per_month&price_max={max_rent}&radius=3&is_shared_accommodation=false&is_student_accommodation=false&results_sort=newest_listings",
        },
        {
            "portal": "SpareRoom (Whole Flats)",
            "category": "mainstream",
            "tag": "Auto-sync en vivo · Joyas ocultas",
            "description": "Sección de pisos/estudios enteros (no habitaciones) en East & North-East London.",
            "url": f"https://www.spareroom.co.uk/flatshare/?search_id=&mode=list&flatshare_type=offered&search=Hackney&miles_from_max=3&max_rent={max_rent}&per=pcm&showme_1beds=Y",
        },
        # ── Alternativos y de nicho (Hackney / Creative / Warehouse) ──
        {
            "portal": "London Live Work",
            "category": "nicho",
            "tag": "Auto-sync en vivo · Live-Work & Lofts",
            "description": "Especialistas en naves, Peanut Factory, Fish Island y unidades live/work con carisma industrial.",
            "url": "https://www.londonlivework.co.uk/",
        },
        {
            "portal": "Gumtree Hackney (Directo)",
            "category": "nicho",
            "tag": "Auto-sync en vivo · Fuera de agencia",
            "description": "Propietarios independientes, estudios creativos y live-work directos en E8 / E9 / N16.",
            "url": f"https://www.gumtree.com/property-to-rent/london/hackney?max_price={max_rent}",
        },
        {
            "portal": "Vibe Warehouses",
            "category": "nicho",
            "tag": "Nicho · Warehouses E9/E3",
            "description": "Conversiones industriales, techos altos y espacios abiertos en Hackney Wick, Homerton y Bow.",
            "url": "https://www.vibewarehouses.co.uk/",
        },
        {
            "portal": "Unique Property Company",
            "category": "nicho",
            "tag": "Nicho · Arquitectura singular",
            "description": "Agencia boutique centrada en lofts, brutalismo, estudios de artista y pisos poco convencionales.",
            "url": "https://www.uniquepropertycompany.co.uk/",
        },
        {
            "portal": "Brickworks London",
            "category": "nicho",
            "tag": "Nicho · East London indie",
            "description": "Agencia independiente y ética en Hackney centrada en casas con personalidad y buen diseño.",
            "url": "https://www.withbrickworks.com/",
        },
        {
            "portal": "The Modern House / Inigo",
            "category": "nicho",
            "tag": "Nicho · Diseño y época",
            "description": "Viviendas curadas por arquitectos y conversiones victorianas/georgianas en Hackney.",
            "url": "https://www.themodernhouse.com/",
        },
        {
            "portal": "SpareRoom (Warehouses)",
            "category": "nicho",
            "tag": "Nicho · Comunidad Loft",
            "description": "Búsqueda filtrada por palabra clave 'warehouse' en Hackney Wick y Manor House.",
            "url": "https://www.spareroom.co.uk/flatshare/?search=Hackney+Wick&keyword=warehouse&per=pcm",
        },
        {
            "portal": "Share to Buy (London Living Rent)",
            "category": "nicho",
            "tag": "Enlace directo · Alquiler protegido",
            "description": "London Living Rent e Intermediate Rent en Hackney y East London (protección Cloudflare: pegar en + analizar).",
            "url": "https://www.sharetobuy.com/properties/?location=Hackney",
        },
        {
            "portal": "Hackney Wick Spaces (Ohana)",
            "category": "nicho",
            "tag": "Enlace directo · Comunidad creativa",
            "description": "Sublets, estudios y espacios creativos en la comunidad de Hackney Wick y el canal (requiere cuenta Ohana).",
            "url": "https://liveohana.ai/",
        },
    ]
