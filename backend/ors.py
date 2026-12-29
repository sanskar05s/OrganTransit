"""OpenRouteService client. API keys are sent in headers and never logged."""
import threading
import time
import math

import httpx
from fastapi import HTTPException

ORS_ENDPOINT = "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson"
CACHE_SECONDS = 600
_cache: dict[tuple[float, float, float, float], tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def get_route(
    origin: tuple[float, float],
    destination: tuple[float, float],
    api_key: str,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    key = tuple(round(value, 4) for value in (*origin, *destination))
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

        payload = {"coordinates": [[origin[1], origin[0]], [destination[1], destination[0]]]}
        response_data = None
        try:
            with httpx.Client(timeout=10.0, transport=transport) as client:
                for attempt in range(2):
                    try:
                        response = client.post(
                            ORS_ENDPOINT,
                            headers={"Authorization": api_key, "Content-Type": "application/json"},
                            json=payload,
                        )
                        if response.status_code == 429 or response.status_code >= 500:
                            if attempt == 0:
                                continue
                            raise HTTPException(status_code=503, detail="route service temporarily unavailable")
                        if response.status_code >= 400:
                            raise HTTPException(status_code=502, detail="route service rejected the request")
                        response_data = response.json()
                        break
                    except HTTPException:
                        raise
                    except (httpx.TimeoutException, httpx.TransportError):
                        if attempt == 0:
                            continue
                        raise HTTPException(status_code=503, detail="route service temporarily unavailable") from None
                    except (ValueError, TypeError, KeyError, IndexError):
                        raise HTTPException(status_code=502, detail="route service returned invalid route data") from None
        except HTTPException:
            raise
        except (httpx.TimeoutException, httpx.TransportError):
            raise HTTPException(status_code=503, detail="route service temporarily unavailable") from None

        if response_data is None:
            raise HTTPException(status_code=503, detail="route service temporarily unavailable") from None
        try:
            feature = response_data["features"][0]
            coordinates = feature["geometry"]["coordinates"]
            summary = feature["properties"]["summary"]
            geometry = [[float(lat), float(lng)] for lng, lat in coordinates]
            distance_m = float(summary["distance"])
            duration_s = float(summary["duration"])
            if (len(geometry) < 2 or not all(math.isfinite(value) for point in geometry for value in point)
                    or not math.isfinite(distance_m) or not math.isfinite(duration_s)
                    or distance_m < 0 or duration_s < 0):
                raise ValueError("invalid route values")
        except (ValueError, TypeError, KeyError, IndexError):
            raise HTTPException(status_code=502, detail="route service returned invalid route data") from None
        result = {"geometry": geometry, "distance_m": distance_m, "duration_s": duration_s}
        _cache[key] = (time.monotonic() + CACHE_SECONDS, result)
        return result
