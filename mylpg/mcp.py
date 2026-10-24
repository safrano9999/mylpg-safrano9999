from typing import Literal

from fastmcp import FastMCP
from haversine import haversine

from .catalog import coordinates, get_station, nearby
from .fetch import refresh, status
from .routing import rank_by_road, road_distance

mcp = FastMCP("myLPG Safrano9999")


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def refresh_lpg_data() -> dict:
    """Update the complete Germany LPG catalog ONLY on explicit user instruction.

    Downloads the official POI CSV and all 16 regional lists. Archives raw sources and
    normalized data in the persistent volume. A failed fetch preserves the current catalog.
    This tool changes the local dataset; never trigger it merely to answer a search.
    """
    return refresh()


@mcp.tool(annotations={"readOnlyHint": True})
def find_lpg_nearby(latitude: float, longitude: float, radius_km: float = 50,
                    sort_by: Literal["distance", "price", "freshness"] = "distance", limit: int = 100,
                    max_price_age_days: int | None = None, include_unavailable: bool = False) -> dict:
    """Search the local LPG catalog within a radius in km. No external calls or automatic fetch.

    Prices are user-reported, not guaranteed live prices. Results include the report date,
    age in days and explicitly labeled straight-line distance. Missing prices remain null.
    """
    return nearby(latitude, longitude, radius_km, sort_by, limit, max_price_age_days, include_unavailable)


@mcp.tool(annotations={"readOnlyHint": True})
def distance_air_km(from_lat: float, from_lon: float, to_lat: float, to_lon: float) -> dict:
    """Calculate the deterministic Haversine straight-line distance. This is not road distance."""
    coordinates(from_lat, from_lon)
    coordinates(to_lat, to_lon)
    return {"distance_air_km": round(haversine((from_lat, from_lon), (to_lat, to_lon)), 3), "method": "haversine"}


@mcp.tool(annotations={"readOnlyHint": True})
def get_lpg_station(station_id: str) -> dict:
    """Read one local station, including price date and coordinate matching status."""
    return get_station(station_id)


@mcp.tool(annotations={"readOnlyHint": True})
def get_data_status() -> dict:
    """Read the current import, source statuses and archived successful fetches. Does not fetch."""
    return status()


@mcp.tool(annotations={"readOnlyHint": True})
async def distance_road_km(origin_latitude: float, origin_longitude: float,
                          destination_latitude: float, destination_longitude: float,
                          provider: Literal["google", "waze"] = "google") -> dict:
    """Request actual driving distance and time through the configured Google or Waze MCP in LiteLLM.

    Uses the routing provider's traffic configuration and consumes provider calls. The
    configured LiteLLM key must currently enable that provider. Never guesses road distance.
    """
    return await road_distance(origin_latitude, origin_longitude, destination_latitude, destination_longitude, provider)


@mcp.tool(annotations={"readOnlyHint": True})
async def rank_lpg_by_road_distance(latitude: float, longitude: float, radius_km: float = 50,
                                   max_candidates: int = 5, provider: Literal["google", "waze"] = "google") -> dict:
    """Select nearby stations locally, then rank up to 20 candidates by real driving distance.

    Each candidate consumes a routing call. Failed routes are clearly marked, never estimated.
    """
    return await rank_by_road(latitude, longitude, radius_km, max_candidates, provider)


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
