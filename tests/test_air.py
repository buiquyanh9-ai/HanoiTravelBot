"""PM2.5 của WAQI là chỉ số phụ AQI, phải quy đổi sang µg/m³; số đo cũ phải được nói rõ."""
from datetime import datetime

from hanoibot import bot
from hanoibot.config import HANOI_TZ
from hanoibot.tools.air import obs_age_hours, pm25_from_aqi

NOW = datetime(2026, 11, 22, 15, 30, tzinfo=HANOI_TZ)


def test_pm25_from_aqi_breakpoints():
    assert pm25_from_aqi(0) == 0.0
    assert pm25_from_aqi(50) == 12.0
    assert pm25_from_aqi(100) == 35.4
    assert pm25_from_aqi(92) == 31.6  # câu trả lời cũ ghi nhầm "PM2.5 92 µg/m³"
    assert pm25_from_aqi(151) == 55.5
    assert pm25_from_aqi(None) is None and pm25_from_aqi("-") is None and pm25_from_aqi(600) is None


def test_obs_age_hours_both_formats():
    assert obs_age_hours("2026-11-22 10:00:00", NOW) == 5.5
    assert obs_age_hours("2026-11-22T15:00", NOW) == 0.5
    assert obs_age_hours("", NOW) is None


def test_air_line_waqi_converted_and_stale():
    a = {"aqi": 92, "pm25_aqi": 92, "pm25": 31.6, "level": "trung bình", "measured": True,
         "source": "WAQI – trạm Hà Nội (đo thật)", "obs_time": "2026-11-22 10:00:00"}
    vi = bot.air_line(a, NOW, "vi")
    assert "PM2.5 ≈31.6 µg/m³ (quy đổi từ chỉ số phụ 92)" in vi and "lúc 10:00" in vi and "cũ 5 giờ" in vi
    assert "92 µg/m³" not in vi
    en = bot.air_line(a, NOW, "en")
    assert "≈31.6 µg/m³" in en and "at 10:00" in en and "5 hours old" in en


def test_air_line_fresh_open_meteo_no_stale_note():
    a = {"aqi": 80, "pm25": 25.3, "level": "trung bình", "measured": False,
         "source": "Open-Meteo Air Quality (ước tính mô hình)", "obs_time": "2026-11-22T15:00"}
    vi = bot.air_line(a, NOW, "vi")
    assert "PM2.5 25.3 µg/m³" in vi and "cũ" not in vi and "quy đổi" not in vi
