"""Chất lượng không khí. Ưu tiên WAQI (số ĐO THẬT từ trạm quan trắc), thiếu token thì dùng Open-Meteo (ước tính mô hình CAMS)."""
from __future__ import annotations

from datetime import datetime

from ..config import WAQI_TOKEN
from ._http import cached, get_json


def aqi_level(aqi: float | None) -> str:
    if aqi is None:
        return "không rõ"
    for limit, label in [(50, "tốt"), (100, "trung bình"), (150, "kém cho nhóm nhạy cảm"), (200, "kém"), (300, "rất kém")]:
        if aqi <= limit:
            return label
    return "nguy hại"


# Bảng PM2.5 của US EPA mà WAQI dùng: (nồng độ thấp, cao µg/m³, AQI thấp, cao).
# WAQI trả iaqi.pm25.v là CHỈ SỐ PHỤ AQI, không phải µg/m³, nên phải quy đổi ngược.
_PM25_BREAKPOINTS = [
    (0.0, 12.0, 0, 50), (12.1, 35.4, 51, 100), (35.5, 55.4, 101, 150), (55.5, 150.4, 151, 200),
    (150.5, 250.4, 201, 300), (250.5, 350.4, 301, 400), (350.5, 500.4, 401, 500),
]


def pm25_from_aqi(aqi) -> float | None:
    """Chỉ số phụ AQI PM2.5 (thang US EPA) -> nồng độ µg/m³, làm tròn 1 chữ số."""
    try:
        a = float(aqi)
    except (TypeError, ValueError):
        return None
    if a < 0:
        return None
    for c_lo, c_hi, i_lo, i_hi in _PM25_BREAKPOINTS:
        if a <= i_hi:
            return round(c_lo + (max(a, i_lo) - i_lo) * (c_hi - c_lo) / (i_hi - i_lo), 1)
    return None  # trên 500: ngoài thang, không đoán


def obs_age_hours(obs_time, now: datetime) -> float | None:
    """Số giờ từ lúc đo đến `now` (giờ Hà Nội). obs_time dạng '2026-11-22 10:00:00' hoặc '2026-11-22T10:00'."""
    try:
        t = datetime.fromisoformat(str(obs_time)[:19])
    except ValueError:
        return None
    if t.tzinfo is None and now.tzinfo is not None:
        t = t.replace(tzinfo=now.tzinfo)
    return (now - t).total_seconds() / 3600


def get_air(lat: float, lon: float) -> dict:
    if WAQI_TOKEN:
        def fetch_waqi() -> dict:
            j = get_json(f"https://api.waqi.info/feed/geo:{lat};{lon}/", params={"token": WAQI_TOKEN})
            if j.get("status") != "ok":
                raise RuntimeError(f"WAQI: {j.get('data')}")
            d = j["data"]
            return {
                "source": f"WAQI – trạm {d['city']['name']} (đo thật)", "measured": True,
                "aqi": d.get("aqi"), "pm25_aqi": (pm25_aqi := d.get("iaqi", {}).get("pm25", {}).get("v")),
                "pm25": pm25_from_aqi(pm25_aqi),
                "obs_time": d.get("time", {}).get("s"),
            }
        res = cached(f"waqi:{lat:.3f},{lon:.3f}", 30 * 60, fetch_waqi)
        if "aqi" in res:
            res["level"] = aqi_level(res["aqi"])
            return res

    def fetch_om() -> dict:
        j = get_json(
            "https://air-quality-api.open-meteo.com/v1/air-quality",
            params={"latitude": lat, "longitude": lon, "current": "us_aqi,pm2_5", "timezone": "Asia/Bangkok"},
        )
        c = j["current"]
        return {"source": "Open-Meteo Air Quality (ước tính mô hình)", "measured": False,
                "aqi": c["us_aqi"], "pm25": c["pm2_5"], "obs_time": c["time"]}

    res = cached(f"om_air:{lat:.3f},{lon:.3f}", 30 * 60, fetch_om)
    res["level"] = aqi_level(res.get("aqi"))
    return res
