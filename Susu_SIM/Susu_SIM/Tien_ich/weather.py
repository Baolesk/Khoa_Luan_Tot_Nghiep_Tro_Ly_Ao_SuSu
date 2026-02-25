"""# -*- coding: utf-8 -*-

import json
import re
import typing
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
WX_URL  = "https://api.open-meteo.com/v1/forecast"

# 63 tỉnh/thành
PROVINCES_63: typing.List[str] = [
    "Hà Nội", "Hải Phòng", "Đà Nẵng", "TP Hồ Chí Minh", "Cần Thơ",
    "Hà Giang", "Cao Bằng", "Lào Cai", "Bắc Kạn", "Lạng Sơn",
    "Tuyên Quang", "Yên Bái", "Thái Nguyên", "Phú Thọ", "Bắc Giang",
    "Quảng Ninh", "Lai Châu", "Điện Biên", "Sơn La", "Hòa Bình",
    "Vĩnh Phúc", "Bắc Ninh", "Hải Dương", "Hưng Yên", "Hà Nam",
    "Nam Định", "Thái Bình", "Ninh Bình",
    "Thanh Hóa", "Nghệ An", "Hà Tĩnh", "Quảng Bình", "Quảng Trị", "Thừa Thiên Huế",
    "Quảng Nam", "Quảng Ngãi", "Bình Định", "Phú Yên", "Khánh Hòa",
    "Ninh Thuận", "Bình Thuận",
    "Kon Tum", "Gia Lai", "Đắk Lắk", "Đắk Nông", "Lâm Đồng",
    "Bình Phước", "Tây Ninh", "Bình Dương", "Đồng Nai", "Bà Rịa - Vũng Tàu",
    "Long An", "Tiền Giang", "Bến Tre", "Trà Vinh", "Vĩnh Long",
    "Đồng Tháp", "An Giang", "Kiên Giang", "Hậu Giang", "Sóc Trăng",
    "Bạc Liêu", "Cà Mau",
]

# Alias phổ biến -> tỉnh/thành chuẩn
ALIAS = {
    "hcm": "TP Hồ Chí Minh",
    "tphcm": "TP Hồ Chí Minh",
    "tp hcm": "TP Hồ Chí Minh",
    "tp. hcm": "TP Hồ Chí Minh",
    "sai gon": "TP Hồ Chí Minh",
    "sài gòn": "TP Hồ Chí Minh",
    "ho chi minh": "TP Hồ Chí Minh",
    "tp ho chi minh": "TP Hồ Chí Minh",
    "ha noi": "Hà Nội",
    "hà nội": "Hà Nội",
}

WMO = {
    0: "Trời quang", 1: "Nhiều lúc nắng", 2: "Có mây", 3: "Nhiều mây",
    45: "Sương mù", 48: "Sương mù rơi",
    51: "Mưa phùn nhẹ", 53: "Mưa phùn", 55: "Mưa phùn nặng hạt",
    56: "Mưa phùn băng nhẹ", 57: "Mưa phùn băng nặng",
    61: "Mưa nhẹ", 63: "Mưa vừa", 65: "Mưa to",
    66: "Mưa băng nhẹ", 67: "Mưa băng to",
    71: "Tuyết nhẹ", 73: "Tuyết vừa", 75: "Tuyết to",
    77: "Băng tuyết",
    80: "Mưa rào nhẹ", 81: "Mưa rào vừa", 82: "Mưa rào to",
    85: "Mưa tuyết rào nhẹ", 86: "Mưa tuyết rào to",
    95: "Dông", 96: "Dông có mưa đá nhẹ", 99: "Dông có mưa đá to",
}

def _http_get(url: str, params: dict, timeout: int = 15) -> dict:
    qs = urllib.parse.urlencode(params)
    full = f"{url}?{qs}"
    req = urllib.request.Request(full, headers={"User-Agent": "weather-63-vn/1.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return json.loads(data.decode("utf-8"))

def _strip_accents_like(text: str) -> str:
    # Không remove dấu hoàn toàn (vì Python stdlib không có unidecode),
    # chỉ normalize khoảng trắng + lower.
    s = (text or "").lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _extract_location_from_text(text: str) -> str:
  
    if not text:
        return ""
    s = text.strip()

    # bỏ dấu câu cuối
    s = re.sub(r"[?!.]+$", "", s).strip()

    low = _strip_accents_like(s)

    # nếu người dùng chỉ nói "thời tiết" / "dự báo" thì không có location
    if low in ["thời tiết", "thoi tiet", "dự báo", "du bao", "xem thời tiết", "xem thoi tiet"]:
        return ""

    # loại bỏ cụm từ dẫn (cố gắng giữ lại phần địa điểm)
    # ưu tiên cắt sau "ở/tại"
    m = re.search(r"\b(ở|o|tại|tai|khu vực|khu vuc)\b(.+)$", low)
    if m:
        loc = m.group(2).strip(" ,:-")
    else:
        # nếu không có "ở/tại" thì bỏ các từ thừa đầu câu
        loc = low

    # remove các từ thừa
    fillers = [
        "tôi", "toi", "muốn", "muon", "xem", "coi", "dự báo", "du bao",
        "thời tiết", "thoi tiet",
        "hôm nay", "hom nay",
        "của", "ve", "về",
        "tỉnh", "tinh",
        "thành phố", "thanh pho",
        "tp", "tp.", "thủ đô", "thu do",
        "ở", "o", "tại", "tai",
    ]
    for f in sorted(fillers, key=len, reverse=True):
        loc = re.sub(r"\b" + re.escape(f) + r"\b", " ", loc)

    loc = re.sub(r"\s+", " ", loc).strip(" ,.;:-")

    # alias
    loc_low = _strip_accents_like(loc)
    if loc_low in ALIAS:
        return ALIAS[loc_low]

    # nếu người dùng nói đúng tên 1 tỉnh/thành trong 63
    # (so sánh kiểu lower đơn giản)
    for p in PROVINCES_63:
        if _strip_accents_like(p) == loc_low:
            return p

    # Capitalize nhẹ (không chuẩn 100% nhưng ok)
    if loc:
        return loc[:1].upper() + loc[1:]
    return ""

def _pick_best_result(query_loc: str, results: list) -> typing.Optional[dict]:
    
    if not results:
        return None

    qn = _strip_accents_like(query_loc)

    def score(r: dict) -> int:
        name = r.get("name") or ""
        admin1 = r.get("admin1") or ""
        country = r.get("country_code") or r.get("country") or ""
        s = 0

        nn = _strip_accents_like(name)
        a1 = _strip_accents_like(admin1)

        # đúng Việt Nam
        if str(country).upper() in ["VN", "VIETNAM", "VIỆT NAM"]:
            s += 3

        # khớp tên
        if nn == qn:
            s += 6
        elif qn and qn in nn:
            s += 3

        # khớp admin1 (cực quan trọng để tránh Đồng Tháp - Nghệ An)
        if a1 == qn:
            s += 10
        elif qn and qn in a1:
            s += 4

        # nếu query là một tỉnh trong danh sách 63 -> ưu tiên kết quả có admin1 trùng
        if any(_strip_accents_like(p) == qn for p in PROVINCES_63):
            if a1 == qn:
                s += 10

        return s

    best = max(results, key=score)
    return best

def _geocode_vn_smart(name: str) -> typing.Optional[dict]:
    
    params = {
        "name": name,
        "count": 10,
        "language": "vi",
        "format": "json",
        "country": "VN",
    }
    try:
        data = _http_get(GEO_URL, params)
        results = data.get("results") or []
        if not results:
            return None
        best = _pick_best_result(name, results)
        if not best:
            return None
        return {
            "name": name,
            "display_name": best.get("name"),
            "latitude": best.get("latitude"),
            "longitude": best.get("longitude"),
            "admin1": best.get("admin1"),
        }
    except Exception:
        return None

def _fetch_weather(lat: float, lon: float) -> typing.Optional[dict]:
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min",
        "timezone": "Asia/Bangkok",
    }
    try:
        data = _http_get(WX_URL, params)
        current = data.get("current") or {}
        daily   = data.get("daily") or {}

        wc = int(current.get("weather_code")) if current.get("weather_code") is not None else None
        desc_now = WMO.get(wc, f"Mã {wc}") if wc is not None else "—"
        t_now = current.get("temperature_2m")

        tmax = (daily.get("temperature_2m_max") or [None])[0]
        tmin = (daily.get("temperature_2m_min") or [None])[0]
        wc_d = (daily.get("weather_code") or [None])[0]
        desc_day = WMO.get(int(wc_d), f"Mã {wc_d}") if wc_d is not None else "—"

        return {"now_desc": desc_now, "now_temp": t_now, "day_desc": desc_day, "tmax": tmax, "tmin": tmin}
    except Exception:
        return None

def _fmt_temp(x):
    try:
        return f"{round(float(x))}°C"
    except Exception:
        return "—"

# ================== API công khai ================== #
def get_time_report() -> str:
    tz = timezone(timedelta(hours=7))
    now = datetime.now(tz)
    weekday_vi = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"][now.weekday()]
    return f"{weekday_vi}, ngày {now:%d/%m/%Y} — {now:%H:%M:%S} (giờ VN)"

def get_weather_city(text_or_city: str) -> str:
    
    raw = (text_or_city or "").strip()
    if not raw:
        return "Bạn muốn xem thời tiết ở đâu?"

    loc = _extract_location_from_text(raw)
    if not loc:
        return "Bạn muốn xem thời tiết ở tỉnh/thành hoặc địa điểm nào?"

    g = _geocode_vn_smart(loc)
    if not g or g.get("latitude") is None:
        return f"Không tìm thấy địa danh ở Việt Nam: {loc}"

    w = _fetch_weather(g["latitude"], g["longitude"])
    if not w:
        return f"{loc}: lỗi lấy dữ liệu thời tiết."

    dn = g.get("display_name") or loc
    reg = f" — {g['admin1']}" if g.get("admin1") else ""
    return f"{dn}{reg}: {w['now_desc']}, {_fmt_temp(w['now_temp'])} | Hôm nay: {w['day_desc']}, cao {_fmt_temp(w['tmax'])}, thấp {_fmt_temp(w['tmin'])}"

def get_weather_all() -> str:
    results: typing.List[str] = []
    geo_ok: typing.List[dict] = []

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_geocode_vn_smart, n): n for n in PROVINCES_63}
        for fut in as_completed(futs):
            n = futs[fut]
            g = fut.result()
            if g and g.get("latitude") is not None:
                geo_ok.append(g)
            else:
                results.append(f"- {n}: Không tìm thấy toạ độ")

    for n in PROVINCES_63:
        g = next((x for x in geo_ok if x["name"] == n), None)
        if not g:
            continue
        w = _fetch_weather(g["latitude"], g["longitude"])
        if not w:
            results.append(f"- {n}: Lỗi lấy thời tiết")
            continue
        dn = g.get("display_name") or n
        reg = f" — {g['admin1']}" if g.get("admin1") else ""
        results.append(
            f"- {dn}{reg}: {w['now_desc']}, {_fmt_temp(w['now_temp'])} | "
            f"Hôm nay: {w['day_desc']}, cao {_fmt_temp(w['tmax'])}, thấp {_fmt_temp(w['tmin'])}"
        )

    return "\n".join(results)
    """
import requests
import datetime
import time

OWM_API_KEY = "fe8d8c65cf345889139d8e545f57819a"
OWM_URL = "https://api.openweathermap.org/data/2.5/weather"


def get_weather_by_city(city: str) -> str:
    if not city:
        return "Bạn muốn xem thời tiết ở đâu ạ?"

    params = {
        "q": f"{city},VN",
        "appid": OWM_API_KEY,
        "units": "metric",
        "lang": "vi"
    }

    try:
        response = requests.get(OWM_URL, params=params, timeout=10)
        data = response.json()
    except Exception:
        return "Không thể kết nối dịch vụ thời tiết."

    # ❗ OpenWeatherMap trả cod là INT
    if data.get("cod") != 200:
        return f"Không tìm thấy địa chỉ ở Việt Nam: {city}"

    main = data["main"]
    sys = data["sys"]
    weather = data["weather"][0]

    temp = main["temp"]
    pressure = main["pressure"]
    humidity = main["humidity"]

    sunrise = datetime.datetime.fromtimestamp(sys["sunrise"])
    sunset = datetime.datetime.fromtimestamp(sys["sunset"])

    now = datetime.datetime.now()

    content = (
        f"Hôm nay là ngày {now.day} tháng {now.month} năm {now.year}. "
        f"Mặt trời mọc lúc {sunrise.hour} giờ {sunrise.minute} phút, "
        f"lặn lúc {sunset.hour} giờ {sunset.minute} phút. "
        f"Nhiệt độ trung bình {temp} độ C. "
        f"Áp suất không khí {pressure} hecto Pascal. "
        f"Độ ẩm {humidity} phần trăm. "
        f"Thời tiết: {weather['description']}."
    )

    return content

