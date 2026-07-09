import requests

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def get_current_weather(lat: float, lon: float) -> dict:
    """Fetch current weather for a point. Open-Meteo requires no API key."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,precipitation,wind_speed_10m,weather_code",
    }
    response = requests.get(FORECAST_URL, params=params, timeout=20)
    response.raise_for_status()
    current = response.json()["current"]

    return {
        "temperature_c": current["temperature_2m"],
        "precipitation_mm": current["precipitation"],
        "wind_speed_kmh": current["wind_speed_10m"],
        "weather_code": current["weather_code"],
    }
