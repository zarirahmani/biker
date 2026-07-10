import requests
from datetime import datetime, timedelta

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def get_current_weather(lat: float, lon: float) -> dict:
    """Fetch current weather and next-hour forecast for a point. No API key needed."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,precipitation,wind_speed_10m,weather_code",
        "hourly": "temperature_2m,precipitation_probability,precipitation,wind_speed_10m,weather_code",
        "forecast_days": 1,
        "timezone": "auto",
    }
    response = requests.get(FORECAST_URL, params=params, timeout=20)
    response.raise_for_status()
    data = response.json()

    current = data["current"]
    hourly = data["hourly"]

    # current["time"] is "YYYY-MM-DDTHH:MM" in the location's local timezone.
    # Add one hour and snap to the hour boundary to get the next forecast slot.
    current_dt = datetime.strptime(current["time"], "%Y-%m-%dT%H:%M")
    next_hour_str = (current_dt.replace(minute=0) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    next_idx = next((i for i, t in enumerate(hourly["time"]) if t == next_hour_str), None)

    result = {
        "current": {
            "temperature_c": current["temperature_2m"],
            "precipitation_mm": current["precipitation"],
            "wind_speed_kmh": current["wind_speed_10m"],
            "weather_code": current["weather_code"],
        },
    }

    if next_idx is not None:
        result["next_hour_forecast"] = {
            "temperature_c": hourly["temperature_2m"][next_idx],
            "precipitation_probability_pct": hourly["precipitation_probability"][next_idx],
            "precipitation_mm": hourly["precipitation"][next_idx],
            "wind_speed_kmh": hourly["wind_speed_10m"][next_idx],
            "weather_code": hourly["weather_code"][next_idx],
        }

    return result
