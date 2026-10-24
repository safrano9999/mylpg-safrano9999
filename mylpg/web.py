import logging
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from filelock import FileLock, Timeout

from .catalog import current_path, get_station, nearby
from .fetch import refresh, status
from .settings import settings

app = FastAPI(title="myLPG App & MCP", version="1.0.0")


def background_refresh():
    try:
        refresh()
    except Exception:
        logging.exception("Full LPG update failed; current catalog retained")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return Path(__file__).with_name("index.html").read_text()


@app.get("/health")
def health():
    return {"status": "ok", "service": "mylpg-safrano9999"}


@app.get("/api/status")
def data_status():
    return status()


@app.post("/api/update", status_code=202)
def update(tasks: BackgroundTasks):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = FileLock(settings.data_dir / "fetch.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        raise HTTPException(409, "A full update is already running")
    else:
        lock.release()
    tasks.add_task(background_refresh)
    return {"status": "accepted", "message": "Full update scheduled; previous catalog stays available"}


@app.get("/api/search")
def search(latitude: float, longitude: float, radius_km: float = 50,
           sort_by: Literal["distance", "price", "freshness"] = "distance", limit: int = 100,
           max_price_age_days: int | None = None, include_unavailable: bool = False):
    try:
        return nearby(latitude, longitude, radius_km, sort_by, limit, max_price_age_days, include_unavailable)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/stations/{station_id}")
def station(station_id: str):
    try:
        return get_station(station_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/export.csv")
def export():
    try:
        return FileResponse(current_path() / "stations.csv", media_type="text/csv", filename="mylpg-stations.csv")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
