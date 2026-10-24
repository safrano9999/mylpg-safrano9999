import json
import math
from typing import Literal

import httpx

from .catalog import coordinates, nearby
from .settings import settings


async def road_distance(origin_latitude: float, origin_longitude: float, destination_latitude: float,
                        destination_longitude: float, provider: Literal["google", "waze"] = "google"):
    coordinates(origin_latitude, origin_longitude)
    coordinates(destination_latitude, destination_longitude)
    if provider not in ("google", "waze"):
        raise ValueError("provider must be google or waze")
    sid = settings.google_server_id if provider == "google" else settings.waze_server_id
    if not settings.litellm_bearer or not sid:
        raise ValueError("Routing requires a configured LiteLLM bearer and provider server ID")
    origin = f"{origin_latitude},{origin_longitude}"
    destination = f"{destination_latitude},{destination_longitude}"
    args = {"origin": origin, "destination": destination}
    if provider == "google":
        args["travel_mode"] = "DRIVE"
    else:
        args["region"] = "eu"
    body = {"server_id": sid, "name": "routes_compute" if provider == "google" else "get_travel_time", "arguments": args}
    async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
        response = await client.post(settings.litellm_url.rstrip("/") + "/mcp-rest/tools/call", json=body,
                                     headers={"Authorization": "Bearer " + settings.litellm_bearer})
        response.raise_for_status()
        result = response.json()
    result = result.get("result", result)
    if result.get("isError"):
        raise ValueError("Routing provider returned an error: " + str(result.get("content")))
    data = result.get("structuredContent")
    if not data:
        contents = [c["text"] for c in result.get("content", []) if c.get("type") == "text"]
        data = json.loads(contents[0]) if contents else {}
    if provider == "google":
        routes = data.get("routes", [])
        if not routes:
            raise ValueError("No road route returned by Google")
        route = routes[0]
        distance = route["distanceMeters"] / 1000
        duration = float(route["duration"].removesuffix("s"))
        static_duration = float(route["staticDuration"].removesuffix("s")) if route.get("staticDuration") else None
    else:
        distance = float(data["distance_km"])
        duration = float(data["duration_minutes"]) * 60
        static_duration = None
    if not math.isfinite(distance) or not math.isfinite(duration) or distance < 0 or duration < 0:
        raise ValueError("Provider returned an invalid distance or duration")
    return {"provider": provider, "source": "Google Routes" if provider == "google" else "Waze",
            "distance_road_km": round(distance, 3), "duration_seconds": duration,
            "static_duration_seconds": static_duration, "traffic_mode": "provider_configured"}


async def rank_by_road(latitude: float, longitude: float, radius_km: float = 50,
                       max_candidates: int = 5, provider: Literal["google", "waze"] = "google"):
    if not 1 <= max_candidates <= 20:
        raise ValueError("max_candidates must be 1..20")
    result = nearby(latitude, longitude, radius_km, limit=max_candidates)
    for station in result["stations"]:
        try:
            station["road"] = await road_distance(latitude, longitude, station["latitude"], station["longitude"], provider)
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            station["road"] = None
            station["road_error"] = str(exc)
    result["stations"].sort(key=lambda s: s["road"]["distance_road_km"] if s.get("road") else math.inf)
    result["road_candidate_limit"] = max_candidates
    result["road_candidates_selected_by"] = "distance_air_km"
    return result
