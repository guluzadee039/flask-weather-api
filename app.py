"""Flask Weather API.

A small REST API that wraps the free Open-Meteo services (no API key needed):
  * Geocoding API - city name -> coordinates
  * Forecast API  - current weather and multi-day forecast

Every response, including errors, is JSON.
"""
import os
from collections import Counter

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)
app.json.sort_keys = False  # keep keys in the order they are written

# The URLs can be overridden with environment variables (used for testing).
GEOCODING_URL = os.environ.get(
    "GEOCODING_URL", "https://geocoding-api.open-meteo.com/v1/search"
)
FORECAST_URL = os.environ.get("FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
REQUEST_TIMEOUT = 10  # seconds

ALLOWED_ACTIVITIES = ("running", "cycling", "walking", "picnic", "general")

# WMO weather interpretation codes -> readable text
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------
class ApiError(Exception):
    """An error that is turned into a JSON response with a given status."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


@app.errorhandler(ApiError)
def handle_api_error(err):
    return jsonify({"error": err.message, "status": err.status}), err.status


@app.errorhandler(400)
def handle_400(_err):
    return jsonify({"error": "Bad request", "status": 400}), 400


@app.errorhandler(404)
def handle_404(_err):
    return jsonify({"error": "Resource not found", "status": 404}), 404


@app.errorhandler(405)
def handle_405(_err):
    return jsonify({"error": "Method not allowed for this endpoint", "status": 405}), 405


@app.errorhandler(500)
def handle_500(_err):
    return jsonify({"error": "Internal server error", "status": 500}), 500


# --------------------------------------------------------------------------
# External API helpers
# --------------------------------------------------------------------------
def fetch_json(url, params):
    """GET a JSON document from an external API; any failure becomes a 502."""
    try:
        resp = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    except requests.RequestException:
        raise ApiError(502, "External weather service is unreachable")
    if resp.status_code != 200:
        raise ApiError(
            502, f"External weather service returned status {resp.status_code}"
        )
    try:
        return resp.json()
    except ValueError:
        raise ApiError(502, "External weather service returned invalid data")


def geocode(city):
    """Return location info for a city name, or raise a 404 if not found."""
    data = fetch_json(
        GEOCODING_URL,
        {"name": city, "count": 1, "language": "en", "format": "json"},
    )
    results = data.get("results")
    if not results:
        raise ApiError(404, f"City '{city}' not found")
    place = results[0]
    return {
        "name": place.get("name", city),
        "country": place.get("country"),
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "timezone": place.get("timezone"),
    }


def get_current(place):
    """Current weather for a location returned by geocode()."""
    data = fetch_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "precipitation,weather_code,wind_speed_10m",
            "timezone": "auto",
        },
    )
    current = data.get("current")
    if not current or current.get("temperature_2m") is None:
        raise ApiError(502, "External weather service returned incomplete data")
    return current


def get_daily(place, days):
    """Daily forecast for the given number of days."""
    data = fetch_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,"
            "precipitation_probability_max,wind_speed_10m_max,weather_code",
            "forecast_days": days,
            "timezone": "auto",
        },
    )
    daily = data.get("daily")
    if not daily or not daily.get("time"):
        raise ApiError(502, "External weather service returned incomplete data")
    return daily


def c_to_f(celsius):
    return round(celsius * 9 / 5 + 32, 1)


def describe(code):
    return WMO_CODES.get(code, "Unknown")


def clean_city(value):
    """Validate a city name coming from the URL or a JSON body."""
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, "Field 'city' must be a non-empty string")
    value = value.strip()
    if len(value) > 100:
        raise ApiError(400, "City name is too long (max 100 characters)")
    return value


def get_json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "Request body must be a valid JSON object")
    return data


# --------------------------------------------------------------------------
# Calculations used by /weather/analyze
# --------------------------------------------------------------------------
def mean(values):
    return sum(values) / len(values)


def comfort_score(avg_temp, avg_wind, total_precip, avg_rain_prob, temp_range, days):
    """Return a 0-100 comfort score. Starts at 100 and subtracts penalties."""
    score = 100.0
    # Temperature: ideal zone is 18-24 C
    if avg_temp < 18:
        score -= (18 - avg_temp) * 2.5
    elif avg_temp > 24:
        score -= (avg_temp - 24) * 3
    # Rain amount per day (max penalty 25) and rain probability (max penalty 15)
    score -= min(total_precip / days * 4, 25)
    score -= avg_rain_prob * 0.15
    # Wind above 20 km/h (max penalty 20)
    if avg_wind > 20:
        score -= min((avg_wind - 20) * 0.8, 20)
    # Large day-to-night swings (max penalty 10)
    if temp_range > 12:
        score -= min((temp_range - 12) * 0.5, 10)
    return int(round(max(0, min(100, score))))


def comfort_label(score):
    if score >= 80:
        return "excellent"
    if score >= 60:
        return "good"
    if score >= 40:
        return "moderate"
    return "poor"


def clothing_advice(avg_temp, total_precip, max_rain_prob, max_wind):
    if avg_temp < 0:
        advice = "Freezing: heavy winter coat, hat, gloves and a scarf."
    elif avg_temp < 10:
        advice = "Cold: warm coat, sweater and long trousers."
    elif avg_temp < 18:
        advice = "Cool: a light jacket or a sweater."
    elif avg_temp < 25:
        advice = "Mild: a T-shirt with a light layer for the evening."
    else:
        advice = "Hot: light, breathable clothes, sunglasses and water."
    extras = []
    if max_rain_prob >= 50 or total_precip >= 2:
        extras.append("take an umbrella or a waterproof jacket")
    if max_wind >= 30:
        extras.append("wear a windproof layer")
    if extras:
        advice += " Also: " + " and ".join(extras) + "."
    return advice


def activity_recommendation(activity, avg_temp, max_wind, total_precip, max_rain_prob, score):
    """Rate the chosen activity as good / fair / poor with a short message."""
    problems = []
    if activity == "running":
        if avg_temp < 0 or avg_temp > 28:
            problems.append("temperature is outside the comfortable running range")
        if max_wind >= 30:
            problems.append("strong wind")
        if total_precip >= 5:
            problems.append("significant rain")
    elif activity == "cycling":
        if avg_temp < 3 or avg_temp > 32:
            problems.append("temperature is not suitable for cycling")
        if max_wind >= 25:
            problems.append("wind is strong for cycling")
        if total_precip >= 3 or max_rain_prob >= 60:
            problems.append("rain makes roads slippery")
    elif activity == "walking":
        if avg_temp < -5 or avg_temp > 33:
            problems.append("extreme temperature")
        if total_precip >= 8:
            problems.append("heavy rain")
    elif activity == "picnic":
        if avg_temp < 15 or avg_temp > 32:
            problems.append("temperature is not suitable for a picnic")
        if max_rain_prob >= 40 or total_precip >= 1:
            problems.append("rain is likely")
        if max_wind >= 25:
            problems.append("wind is too strong")
    else:  # general
        if score < 40:
            problems.append("overall comfort is low")

    if not problems:
        rating = "good" if score >= 60 else "fair"
    elif len(problems) == 1 and score >= 40:
        rating = "fair"
    else:
        rating = "poor"

    if problems:
        message = f"{activity.capitalize()} is {rating} for this period: " + ", ".join(problems) + "."
    else:
        message = f"Conditions look {rating} for {activity} in this period."
    return {"activity": activity, "rating": rating, "message": message}


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------
@app.route("/", methods=["GET"])
def index():
    return jsonify(
        {
            "name": "Flask Weather API",
            "version": "1.0",
            "description": "Weather data and simple analysis based on the Open-Meteo API.",
            "endpoints": [
                {"method": "GET", "path": "/", "description": "API information and endpoint list"},
                {"method": "GET", "path": "/weather/<city>", "description": "Current weather for a city"},
                {
                    "method": "POST",
                    "path": "/weather/analyze",
                    "description": "Multi-day forecast analysis with comfort score and advice",
                    "body_example": {"city": "Baku", "days": 3, "activity": "running"},
                },
                {
                    "method": "POST",
                    "path": "/weather/compare",
                    "description": "Compare current weather of 2-5 cities",
                    "body_example": {"cities": ["Baku", "Istanbul", "London"]},
                },
            ],
        }
    )


@app.route("/weather/<city>", methods=["GET"])
def weather_city(city):
    city = clean_city(city)
    place = geocode(city)
    current = get_current(place)
    temp_c = current["temperature_2m"]
    return jsonify(
        {
            "city": place["name"],
            "country": place["country"],
            "coordinates": {"latitude": place["latitude"], "longitude": place["longitude"]},
            "observed_at": current.get("time"),
            "temperature": {
                "celsius": temp_c,
                "fahrenheit": c_to_f(temp_c),
                "feels_like_celsius": current.get("apparent_temperature"),
            },
            "condition": {
                "code": current.get("weather_code"),
                "description": describe(current.get("weather_code")),
            },
            "wind_speed_kmh": current.get("wind_speed_10m"),
            "humidity_percent": current.get("relative_humidity_2m"),
            "precipitation_mm": current.get("precipitation"),
        }
    )


@app.route("/weather/analyze", methods=["POST"])
def weather_analyze():
    data = get_json_object()

    # --- validation ---
    if "city" not in data:
        raise ApiError(400, "Field 'city' is required")
    city = clean_city(data["city"])

    days = data.get("days", 3)
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 7:
        raise ApiError(400, "Field 'days' must be an integer between 1 and 7")

    activity = data.get("activity", "general")
    if not isinstance(activity, str) or activity.strip().lower() not in ALLOWED_ACTIVITIES:
        raise ApiError(
            400, "Field 'activity' must be one of: " + ", ".join(ALLOWED_ACTIVITIES)
        )
    activity = activity.strip().lower()

    # --- step a: coordinates ---
    place = geocode(city)
    # --- step b: forecast ---
    daily = get_daily(place, days)

    # --- step c: calculations ---
    dates = daily["time"]
    t_max = daily["temperature_2m_max"]
    t_min = daily["temperature_2m_min"]
    precip = [v or 0 for v in daily["precipitation_sum"]]
    prob = [v or 0 for v in daily["precipitation_probability_max"]]
    wind = [v or 0 for v in daily["wind_speed_10m_max"]]
    codes = daily["weather_code"]
    n = len(dates)

    day_means = [(hi + lo) / 2 for hi, lo in zip(t_max, t_min)]
    avg_temp = mean(day_means)
    lowest = min(t_min)
    highest = max(t_max)
    temp_range = highest - lowest
    total_precip = sum(precip)
    avg_prob = mean(prob)
    avg_wind = mean(wind)
    dominant_code = Counter(codes).most_common(1)[0][0]

    score = comfort_score(avg_temp, avg_wind, total_precip, avg_prob, temp_range, n)

    return jsonify(
        {
            "city": place["name"],
            "country": place["country"],
            "days": n,
            "activity": activity,
            "summary": {
                "average_temperature_c": round(avg_temp, 1),
                "min_temperature_c": round(lowest, 1),
                "max_temperature_c": round(highest, 1),
                "temperature_range_c": round(temp_range, 1),
                "total_precipitation_mm": round(total_precip, 1),
                "max_precipitation_probability_percent": max(prob),
                "average_max_wind_kmh": round(avg_wind, 1),
                "dominant_condition": describe(dominant_code),
            },
            "comfort_score": score,
            "comfort_level": comfort_label(score),
            "clothing_advice": clothing_advice(avg_temp, total_precip, max(prob), max(wind)),
            "activity_recommendation": activity_recommendation(
                activity, avg_temp, max(wind), total_precip, max(prob), score
            ),
            "daily": [
                {
                    "date": dates[i],
                    "min_c": t_min[i],
                    "max_c": t_max[i],
                    "precipitation_mm": precip[i],
                    "precipitation_probability_percent": prob[i],
                    "max_wind_kmh": wind[i],
                    "condition": describe(codes[i]),
                }
                for i in range(n)
            ],
        }
    )


@app.route("/weather/compare", methods=["POST"])
def weather_compare():
    data = get_json_object()

    # --- validation ---
    cities = data.get("cities")
    if not isinstance(cities, list):
        raise ApiError(400, "Field 'cities' must be a list of city names")
    if not 2 <= len(cities) <= 5:
        raise ApiError(400, "Field 'cities' must contain between 2 and 5 cities")
    cities = [clean_city(c) for c in cities]
    if len({c.lower() for c in cities}) != len(cities):
        raise ApiError(400, "Field 'cities' must not contain duplicates")

    # --- fetch current weather for each city ---
    results = []
    for name in cities:
        place = geocode(name)
        current = get_current(place)
        temp_c = current["temperature_2m"]
        results.append(
            {
                "city": place["name"],
                "country": place["country"],
                "temperature_c": temp_c,
                "temperature_f": c_to_f(temp_c),
                "condition": describe(current.get("weather_code")),
                "wind_speed_kmh": current.get("wind_speed_10m"),
                "humidity_percent": current.get("relative_humidity_2m"),
            }
        )

    # --- compare ---
    hottest = max(results, key=lambda r: r["temperature_c"])
    coldest = min(results, key=lambda r: r["temperature_c"])
    return jsonify(
        {
            "cities": results,
            "hottest_city": {"city": hottest["city"], "temperature_c": hottest["temperature_c"]},
            "coldest_city": {"city": coldest["city"], "temperature_c": coldest["temperature_c"]},
            "temperature_difference_c": round(hottest["temperature_c"] - coldest["temperature_c"], 1),
            "average_temperature_c": round(mean([r["temperature_c"] for r in results]), 1),
        }
    )


if __name__ == "__main__":
    app.run(debug=True)
