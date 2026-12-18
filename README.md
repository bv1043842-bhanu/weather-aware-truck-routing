# RouteGuard

RouteGuard compares up to three driving routes using the weather forecast for the time a truck is expected to reach each checkpoint. It explains which route it recommends and how much of each trip falls into each risk category.

**Planning limits** · The OSRM driving profile does not enforce truck clearance, axle limits, legal weight, hazmat restrictions or commercial access. Load weight affects the weather assessment only. Check current road conditions and truck restrictions separately.

## Try a trip

1. Select **Example** for Chicago to New York. Choose a future departure in the displayed time zone, enter 35,000 lb and select 25-mile sampling.
2. Choose **Analyze routes**. Compare severe miles, high miles, forecast coverage and travel time. Select a route and click a checkpoint to inspect its ETA and forecast.
3. Switch the corridor overlay to **Wind speed** and move the slider from departure to +24 hours. Use **Fit routes** to return to the trip after zooming in.

The route lines and the overlay answer different questions. Each **route segment** uses forecast conditions around the truck's arrival time. The **corridor overlay** shows one selected time across the whole region, in hourly steps from departure to +48 hours. Moving the slider leaves the trip recommendation unchanged. To compare another departure, change the trip form and run the analysis again.

## How it works

```mermaid
flowchart TD
    UI[React trip planner] --> API[Django REST API]
    API --> G[Open-Meteo geocoding]
    G --> R[OSRM route alternatives]
    R --> C[Checkpoints and arrival times]
    R --> S[Corridor sampling]
    C --> W[Hourly Open-Meteo forecasts]
    S --> W
    W --> A[Arrival-time risk and ranking]
    W --> F[Hourly corridor frames]
    A --> M[MapLibre map and route cards]
    F --> M
```

The backend checks for distinct route alternatives and can request routes through intermediate waypoints. Some trips yield fewer than three options. It samples route geometry at 10, 25 or 50 miles and includes the destination even when the last segment is shorter. Forecast requests use batching and caching. Successful batches remain available if another batch fails.

### Weather and load rules

The highest applicable risk determines the checkpoint rating. At a shared threshold the higher category applies, except that exactly 1.00 in/hr of rain and 3.00 in/hr of snow remain Severe.

| Risk | Wind (mph) | Rain (in/hr) | Snow (in/hr) |
|---|---:|---:|---:|
| Low | <25 | <0.10 | <0.5 |
| Moderate | 25 to <35 | 0.10 to <0.25 | 0.5 to <1.0 |
| High | 35 to <45 | 0.25 to <0.50 | 1.0 to <2.0 |
| Severe | 45 to <55 | 0.50 to 1.00 | 2.0 to 3.0 |
| No Travel | ≥55 | >1.00 | >3.0 |

- At 35 to under 45 mph, loads **over 40,000 lb** raise wind risk to Severe.
- At 45 to under 55 mph, loads **over 30,000 lb** raise wind risk to No Travel.
- At 55 mph or more, every load receives No Travel.

### Choosing a route

Each segment takes the worse of its two endpoint ratings. Missing weather leaves affected mileage unknown. Routes with incomplete coverage or No Travel conditions are ineligible for an automatic recommendation.

For eligible routes, the first difference decides the ranking, in this order:

1. Fewest Severe miles
2. Fewest High miles
3. Lowest distance-weighted average risk, using scores from 0 for Low to 4 for No Travel
4. Shortest travel time

For example, if two routes have no Severe miles, a route with 5 High miles beats one with 20 High miles even if it takes longer. See [risk.py](backend/routing/services/risk.py) for the implementation.

## Run locally

Development environment used for this project — Python 3.14, Node.js 24 and npm. Live analysis requires internet access. Use a WebGL-capable browser for the map.

### 1. Start Django

From Windows Command Prompt:

```bat
git clone https://github.com/bv1043842-bhanu/weather-aware-truck-routing.git
cd weather-aware-truck-routing
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r backend\requirements.txt
cd backend
python manage.py migrate
python manage.py runserver
```

Check [API health](http://127.0.0.1:8000/api/health/). A healthy process returns `{"status":"ok"}`. This endpoint does not contact routing or weather providers.

On macOS or Linux, use `python3 -m venv .venv`, activate with `source .venv/bin/activate`, and use forward slashes in paths.

### 2. Start React

Open a second terminal at the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173). Local defaults use the API at `http://127.0.0.1:8000`. If you change the frontend origin, update Django's `CORS_ALLOWED_ORIGINS` to match it.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health/` | Check the Django process |
| POST | `/api/routes/analyze/` | Return route geometry, checkpoint ETAs, segment risks, coverage, warnings and recommendation |
| POST | `/api/routes/corridor-forecast/` | Return hourly weather frames for sampled points along and beside the routes |

Run this PowerShell example with Django running. It generates a future departure automatically.

```powershell
$trip = @{
    origin = "Chicago, Illinois, USA"
    destination = "New York, New York, USA"
    departure_time = [DateTimeOffset]::UtcNow.AddHours(2).ToString("o")
    load_weight_lbs = 35000
    interval_miles = 25
}
$result = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/routes/analyze/" -ContentType "application/json" -Body ($trip | ConvertTo-Json)
$result.recommendation
```

The corridor endpoint accepts `departure_time`, `load_weight_lbs` and a `routes` array with one to three objects. Each object contains a GeoJSON LineString under `geometry`, with 2–500 longitude/latitude pairs. Compact long geometries before submission. The service samples up to 48 locations for 49 hourly frames. Unavailable forecast hours can leave gaps.

## Verification

From `backend/` with the virtual environment active:

```sh
python manage.py check
python manage.py test
```

For an optional live check, run `python manage.py analyze_chicago_to_new_york`. Results vary with provider availability and weather. The public routing service and the forecast horizon can limit results.

From `frontend/`:

```sh
npm run lint
npm run build
```

After building, check that the map worker loads, route selection opens the correct checkpoints, and forecast playback preserves the camera position.

## Deployment

Use [backend/DEPLOYMENT.md](backend/DEPLOYMENT.md) for Gunicorn, static files, HTTPS and proxy configuration. Configure the backend with `DJANGO_ENV=production`, a private random `DJANGO_SECRET_KEY`, the API hostname in `DJANGO_ALLOWED_HOSTS` and the exact HTTPS frontend origin in `CORS_ALLOWED_ORIGINS`.

Set `VITE_API_BASE_URL` to the public API origin before building the frontend. Publish `frontend/dist/`. Keep secrets out of frontend variables and version control. See the [backend environment template](.env.example) and [frontend template](frontend/.env.example).

## Data and map credits

[Open-Meteo](https://open-meteo.com/) provides geocoding and weather forecasts. [OSRM](https://project-osrm.org/) provides driving routes. The map uses [MapLibre GL JS](https://maplibre.org/), [CARTO](https://carto.com/attributions) and data from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
