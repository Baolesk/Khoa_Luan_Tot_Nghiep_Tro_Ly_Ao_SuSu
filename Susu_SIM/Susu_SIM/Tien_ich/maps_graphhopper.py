# ============================================ #
#  Tien_ich/maps_graphhopper.py
#  GraphHopper: Geocode + Route + open Google Maps
#  Python 3.8 compatible
# ============================================ #
import json
import urllib.parse
import urllib.request
import webbrowser
from typing import Optional, Tuple, Dict, List, Union

# ====== YOUR API KEY ======
GRAPHHOPPER_API_KEY = "40198385-27c4-401b-9131-0c92b803ae0b"

GEOCODE_URL = "https://graphhopper.com/api/1/geocode"
ROUTE_URL   = "https://graphhopper.com/api/1/route"

# ---------- HTTP helper ----------
def _http_json(url: str, params: dict, timeout: int = 25) -> dict:
    qs = urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(
        f"{url}?{qs}",
        headers={"User-Agent": "SuSuMaps/1.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

# ---------- Geocoding ----------
def geocode_place(name: str) -> Optional[Tuple[float, float, str]]:
    """
    Convert a place text to (lat, lon, display_label) using GraphHopper Geocode API.
    Return None if not found.
    """
    if not name:
        return None
    params = {"q": name, "locale": "vi", "limit": 1, "key": GRAPHHOPPER_API_KEY}
    try:
        data = _http_json(GEOCODE_URL, params)
        hits = data.get("hits") or []
        if not hits:
            return None
        h = hits[0]
        p = h.get("point") or {}
        lat, lon = p.get("lat"), p.get("lng")
        if lat is None or lon is None:
            return None
        label = h.get("name") or name
        city  = h.get("city") or h.get("state") or ""
        if city:
            label = f"{label}, {city}"
        return (float(lat), float(lon), label)
    except Exception:
        return None

# ---------- Routing ----------
def route_directions(origin: Tuple[float, float],
                     dest: Tuple[float, float],
                     vehicle: str = "car",
                     locale: str = "vi") -> Optional[Dict]:
    """
    Call GraphHopper Route API (points_encoded=false) and return:
    {
      'distance_m': int,
      'time_ms': int,
      'points': [(lat, lon), ...],                 # polyline points
      'instructions': [                            # turn-by-turn (ordered)
         {'text': str, 'distance': int, 'time': int, 'interval': [i0, i1]}
      ]
    }
    """
    olat, olon = origin
    dlat, dlon = dest

    # Keep order of 'point' by encoding pairs manually
    qs = urllib.parse.urlencode([
        ("point", f"{olat},{olon}"),
        ("point", f"{dlat},{dlon}"),
        ("vehicle", vehicle),
        ("locale", locale),
        ("points_encoded", "false"),
        ("instructions", "true"),
        ("calc_points", "true"),
        ("key", GRAPHHOPPER_API_KEY),
    ])

    try:
        req = urllib.request.Request(ROUTE_URL + "?" + qs, headers={"User-Agent": "SuSuMaps/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))

        paths = data.get("paths") or []
        if not paths:
            return None

        p0 = paths[0]
        coords = (p0.get("points") or {}).get("coordinates") or []  # [ [lon,lat], ... ]
        points: List[Tuple[float, float]] = []
        for xy in coords:
            if isinstance(xy, list) and len(xy) >= 2:
                points.append((float(xy[1]), float(xy[0])))  # to (lat, lon)

        instrs = []
        for i in p0.get("instructions", []):
            instrs.append({
                "text": i.get("text", ""),
                "distance": int(i.get("distance", 0)),
                "time": int(i.get("time", 0)),
                "interval": i.get("interval", [0, 0])
            })

        return {
            "distance_m": int(p0.get("distance", 0)),
            "time_ms": int(p0.get("time", 0)),
            "points": points,
            "instructions": instrs
        }
    except Exception:
        return None

# ---------- Tiny formatters ----------
def fmt_km(m: int) -> str:
    km = m / 1000.0
    return f"{km:.1f} km" if km < 10 else f"{int(round(km))} km"

def fmt_min(ms: int) -> str:
    mins = int(round(ms / 60000.0))
    return f"{mins} phút" if mins >= 1 else "≈1 phút"

# ---------- Open Google Maps (UI như ảnh) ----------
def _gmaps_fmt_place(p: Union[str, tuple]) -> str:
    # Nhận "địa chỉ" (str) hoặc (lat, lon) → chuỗi cho Google Maps
    if isinstance(p, (tuple, list)) and len(p) >= 2:
        return f"{float(p[0])},{float(p[1])}"
    return str(p)

def open_google_maps_directions(origin: Union[str, tuple],
                                destination: Union[str, tuple],
                                travelmode: str = "driving"):
    """
    Mở Google Maps Directions với panel trái như UI bạn muốn.
    origin, destination: địa chỉ (str) hoặc (lat, lon)
    travelmode: driving | walking | bicycling | transit
    """
    base = "https://www.google.com/maps/dir/?api=1"
    qs = urllib.parse.urlencode({
        "origin": _gmaps_fmt_place(origin),
        "destination": _gmaps_fmt_place(destination),
        "travelmode": travelmode,
        "dir_action": "navigate"
    })
    webbrowser.open(f"{base}&{qs}")

