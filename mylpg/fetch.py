import json
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from filelock import FileLock, Timeout
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from .catalog import merge_stations, parse_pois, parse_region, utcnow, write_catalog
from .settings import settings


MAX_BYTES = 20_000_000


def atomic_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    temporary.replace(path)


class Fetcher:
    def __init__(self):
        headers = {"User-Agent": settings.user_agent}
        if settings.http_client == "curl":
            from curl_cffi import requests
            self.client = requests.Session(headers=headers, impersonate="chrome")
        else:
            self.client = httpx.Client(headers=headers, timeout=settings.timeout_seconds, follow_redirects=True, trust_env=False)
        self.robots = RobotFileParser()
        self.last_request = 0
        self.sources = []

    def close(self):
        self.client.close()

    def get(self, url, name, directory, referer=None, robots_check=True):
        base = urlsplit(settings.base_url)
        parsed = urlsplit(url)
        if (parsed.scheme, parsed.netloc) != (base.scheme, base.netloc):
            raise ValueError("Fetch target must be on configured myLPG origin")
        if robots_check and not self.robots.can_fetch(settings.user_agent, url):
            raise ValueError(f"robots.txt disallows {parsed.path}")
        def retryable(error):
            status_code = getattr(getattr(error, "response", None), "status_code", None)
            if status_code is not None:
                return status_code == 429 or status_code >= 500
            return isinstance(error, (httpx.TransportError, OSError)) or type(error).__module__.startswith("curl_cffi")
        started = utcnow()
        for attempt in Retrying(stop=stop_after_attempt(settings.retries), wait=wait_exponential(min=1, max=8),
                                retry=retry_if_exception(retryable), reraise=True):
            with attempt:
                time.sleep(max(0, self.last_request + settings.request_delay_seconds - time.monotonic()))
                self.last_request = time.monotonic()
                response = self.client.get(url, headers={"Referer": referer} if referer else {}, timeout=settings.timeout_seconds)
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After", "")
                    if retry_after.isdecimal():
                        time.sleep(min(int(retry_after), 120))
                response.raise_for_status()
                raw = response.content
                if len(raw) > MAX_BYTES:
                    raise ValueError("Source exceeds 20 MB limit")
                (directory / name).write_bytes(raw)
                self.sources.append({"source": name, "url": url, "status": response.status_code, "bytes": len(raw), "fetched_at": started})
                return raw


def refresh():
    root = settings.data_dir
    root.mkdir(parents=True, exist_ok=True)
    lock = FileLock(root / "fetch.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        return {"status": "busy", "message": "A full refresh is already running"}
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    stage = root / ".staging" / run_id
    raw_dir = stage / "raw"
    raw_dir.mkdir(parents=True)
    status_path = root / "fetch_status.json"
    start = utcnow()
    fetcher = None
    def progress(phase, **extra):
        atomic_json(status_path, {"run_id": run_id, "status": "running", "started_at": start, "updated_at": utcnow(), "phase": phase, **extra})
    try:
        fetcher = Fetcher()
        progress("checking_sources")
        robots = fetcher.get(urljoin(settings.base_url, "/robots.txt"), "robots.txt", raw_dir, robots_check=False)
        fetcher.robots.parse(robots.decode("utf8").splitlines())
        list_url = settings.base_url.rstrip("/") + settings.country_path.rstrip("/") + "/list/"
        index = fetcher.get(list_url, "regions.html", raw_dir)
        soup = BeautifulSoup(index, "html.parser")
        prefix = urlsplit(list_url).path.rstrip("/") + "/"
        links = {}
        for a in soup.select("a[href]"):
            target = urljoin(list_url, a["href"])
            parsed = urlsplit(target)
            slug = parsed.path.rstrip("/").removeprefix(prefix)
            if parsed.path.startswith(prefix) and re.fullmatch("[a-z-]+", slug) and parsed.netloc == urlsplit(list_url).netloc:
                links[slug] = target
        if len(links) != settings.expected_regions:
            raise ValueError(f"Expected {settings.expected_regions} regions, discovered {len(links)}; previous catalog retained")
        poi_page_url = settings.base_url.rstrip("/") + settings.country_path.rstrip("/") + "/poi/"
        poi_html = fetcher.get(poi_page_url, "poi.html", raw_dir)
        poi_soup = BeautifulSoup(poi_html, "html.parser")
        poi_url = next((urljoin(poi_page_url, a["href"]) for a in poi_soup.select("a[href]") if "/csv/" in a["href"] and a["href"].lower().endswith(".zip")), None)
        if not poi_url:
            raise ValueError("No official CSV ZIP download found")
        pois = parse_pois(fetcher.get(poi_url, "poi.zip", raw_dir, referer=poi_page_url))
        records = []
        for number, (region, url) in enumerate(sorted(links.items()), 1):
            progress("fetching_regions", region=region, completed_regions=number - 1, total_regions=len(links))
            raw = fetcher.get(url, region + ".html", raw_dir, referer=list_url)
            records.extend(parse_region(raw, region))
        progress("building_catalog", completed_regions=len(links), total_regions=len(links))
        rows = merge_stations(pois, records)
        write_catalog(stage, rows)
        result = {"run_id": run_id, "status": "complete", "started_at": start, "finished_at": utcnow(),
                  "regions": len(links), "poi_records": len(pois), "listed_records": len(records),
                  "stations": len(rows), "with_coordinates": sum(r.get("latitude") is not None for r in rows),
                  "with_prices": sum(r.get("price_eur_per_liter") is not None for r in rows),
                  "ambiguous": sum(r.get("coordinate_match") == "ambiguous" for r in rows),
                  "unmatched": sum(r.get("coordinate_match") == "unmatched" for r in rows), "sources": fetcher.sources}
        atomic_json(stage / "manifest.json", result)
        archive = root / "archive"
        archive.mkdir(exist_ok=True)
        stage.rename(archive / run_id)
        atomic_json(root / "current.json", {"run_id": run_id})
        atomic_json(status_path, result)
        return result
    except Exception as exc:
        failed = root / "failed"
        failed.mkdir(exist_ok=True)
        result = {"run_id": run_id, "status": "failed", "started_at": start, "finished_at": utcnow(),
                  "error": str(exc), "sources": fetcher.sources if fetcher else [], "previous_catalog_retained": True}
        atomic_json(stage / "manifest.json", result)
        stage.rename(failed / run_id)
        atomic_json(status_path, result)
        raise
    finally:
        if fetcher:
            fetcher.close()
        lock.release()


def status():
    root = settings.data_dir
    result = {"current": None, "last_fetch": None, "archives": []}
    pointer = root / "current.json"
    if pointer.exists():
        current_id = json.loads(pointer.read_text())["run_id"]
        manifest = root / "archive" / current_id / "manifest.json"
        result["current"] = json.loads(manifest.read_text())
    fetch_status = root / "fetch_status.json"
    if fetch_status.exists():
        result["last_fetch"] = json.loads(fetch_status.read_text())
    for path in sorted((root / "archive").glob("*/manifest.json"), reverse=True):
        m = json.loads(path.read_text())
        result["archives"].append({k: m[k] for k in ("run_id", "finished_at", "stations", "with_prices")})
    return result
