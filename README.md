# Flask Weather API

A REST API built with Python **Flask** that returns weather data and simple weather analysis.
Weather data comes from the free **[Open-Meteo](https://open-meteo.com/)** services, which need **no API key**:

- **Geocoding API** – converts a city name into coordinates
- **Forecast API** – current weather and multi-day forecast

Every response, including errors, is JSON (`Content-Type: application/json`).

## Features

- 4 endpoints using both `GET` and `POST`
- External API integration (Open-Meteo Geocoding + Forecast)
- Multi-step processing: geocode, fetch forecast, calculate statistics, return advice
- Input validation and JSON error handling: `400`, `404`, `405`, `502`
- Ready-to-import Postman collection (`postman_collection.json`)

## Project structure

| File | Purpose |
| :--- | :--- |
| `app.py` | Flask application: endpoints, calculations, error handlers |
| `requirements.txt` | Python dependencies (`flask`, `requests`) |
| `postman_collection.json` | Postman collection with all successful and error requests |
| `.gitignore` | Files excluded from Git |

## Setup

```bash
git clone https://github.com/guluzadee039/flask-weather-api.git
cd flask-weather-api

# create and activate a virtual environment
py -m venv venv          # Windows (on Linux/macOS: python3 -m venv venv)
venv\Scripts\activate    # Windows (on Linux/macOS: source venv/bin/activate)

pip install -r requirements.txt
python app.py
```

The API is available at `http://127.0.0.1:5000`. An internet connection is required for the weather endpoints.

## Endpoints

| Method | Endpoint | Description | Status codes |
| :--- | :--- | :--- | :--- |
| GET | `/` | API information and list of endpoints | 200 |
| GET | `/weather/<city>` | Current weather of a city (°C and °F, readable condition, wind, humidity) | 200, 404, 502 |
| POST | `/weather/analyze` | Multi-day forecast analysis: statistics, comfort score, clothing advice, activity recommendation | 200, 400, 404, 502 |
| POST | `/weather/compare` | Compare the current weather of 2-5 cities | 200, 400, 404, 502 |

Any other method on these paths returns `405 Method Not Allowed` (JSON).

### POST /weather/analyze

Request body:

```json
{"city": "Baku", "days": 3, "activity": "running"}
```

| Field | Required | Rules |
| :--- | :--- | :--- |
| `city` | yes | non-empty string |
| `days` | no (default 3) | integer from 1 to 7 |
| `activity` | no (default `general`) | `running`, `cycling`, `walking`, `picnic`, `general` |

Steps: (1) find the city coordinates, (2) fetch the daily forecast for `days` days, (3) calculate average, minimum and maximum temperature, temperature range, total precipitation, maximum rain probability and wind, a `comfort_score` from 0 to 100, `clothing_advice` and an `activity_recommendation`.

### POST /weather/compare

Request body:

```json
{"cities": ["Baku", "Istanbul", "London"]}
```

`cities` must be a list of 2 to 5 different city names. The response contains the current weather of each city, the hottest and coldest city, the temperature difference and the average temperature.

## Example requests

```bash
curl http://127.0.0.1:5000/
curl http://127.0.0.1:5000/weather/Baku
curl http://127.0.0.1:5000/weather/InvalidCity123          # 404
curl -X POST http://127.0.0.1:5000/weather/analyze -H "Content-Type: application/json" -d '{"city": "Baku", "days": 3, "activity": "running"}'
curl -X POST http://127.0.0.1:5000/weather/analyze -H "Content-Type: application/json" -d '{"city": "Baku", "days": 10}'   # 400
curl -X POST http://127.0.0.1:5000/weather/compare -H "Content-Type: application/json" -d '{"cities": ["Baku", "Istanbul", "London"]}'
curl -X POST http://127.0.0.1:5000/weather/compare -H "Content-Type: application/json" -d '{"cities": ["Baku"]}'            # 400
```

On Windows CMD, write the JSON with escaped quotes: `-d "{\"city\": \"Baku\", \"days\": 3}"`.

## Error responses

All errors have the same JSON shape:

```json
{"error": "City 'InvalidCity123' not found", "status": 404}
```

| Status | When |
| :--- | :--- |
| 400 | invalid or missing JSON field, `days` outside 1-7, unknown `activity`, wrong number of cities |
| 404 | city not found, or unknown path |
| 405 | wrong HTTP method for an existing path |
| 502 | Open-Meteo is unreachable or returns an error |

## Postman

Import `postman_collection.json` (Postman: **Import** -> choose the file). The collection variable `baseUrl` is `http://127.0.0.1:5000`. Each request has a small test that checks the status code and the JSON content type.
