import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from dateutil import parser as dates
from haversine import haversine

from .settings import settings


UUID = re.compile(r"([A-F0-9]{8}(?:-[A-F0-9]{4}){3}-[A-F0-9]{12})$", re.I)


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def normalize(value):
    value = unicodedata.normalize("NFKD", value.casefold().replace("ß", "ss"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in value if not unicodedata.combining(c)))


def base_name(value):
    return re.split(r" - (?:temporarily|permanently|only leisure)", value, flags=re.I)[0]


def coordinates(lat, lon):
    if not all(math.isfinite(v) for v in (lat, lon)) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Coordinates must be finite latitude [-90, 90], longitude [-180, 180]")


def date_value(value):
    if not value:
        return None
    try:
        return dates.parse(value.strip().rstrip("."), dayfirst=True).date().isoformat()
    except (ValueError, OverflowError):
        return None


def parse_pois(data):
    stream = io.BytesIO(data)
    if not zipfile.is_zipfile(stream):
        raise ValueError("The official POI download is not a ZIP archive")
    rows = []
    with zipfile.ZipFile(stream) as archive:
        files = [f for f in archive.infolist() if f.filename.lower().endswith(".csv")]
        if not files or sum(f.file_size for f in files) > 20_000_000:
            raise ValueError("Missing or oversized POI CSV")
        for entry in files:
            text = archive.read(entry).decode("utf-8-sig")
            for row in csv.reader(io.StringIO(text)):
                if len(row) < 4:
                    continue
                try:
                    lon, lat = float(row[0]), float(row[1])
                    coordinates(lat, lon)
                except ValueError:
                    continue
                address = re.sub(r"\s*-\s*myLPG\.eu\s*$", "", row[3], flags=re.I).strip()
                rows.append({"name": row[2].strip(), "address": address, "latitude": lat, "longitude": lon})
    unique = {(normalize(r["name"]), r["latitude"], r["longitude"]): r for r in rows}
    if not unique:
        raise ValueError("The official POI CSV contains no valid coordinates")
    return list(unique.values())


def parse_region(html, region):
    soup = BeautifulSoup(html, "html.parser")
    stations = []
    for node in soup.select(".station"):
        def text(selector):
            item = node.select_one(selector)
            return item.get_text(" ", strip=True) if item else ""
        link = node.select_one(".station-name a[href]")
        if link is None:
            continue
        source_url = link["href"]
        match = UUID.search(source_url.rstrip("/"))
        station_id = match[1].lower() if match else hashlib.sha256(source_url.encode()).hexdigest()[:32]
        price_text = text(".station-price")
        price = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*(?:EUR|€)\s*/\s*L", price_text, re.I)
        reported = re.search(r"\(([^)]+)\)", price_text)
        name = text(".station-name")
        address = " ".join(filter(None, [text(".station-address"), text(".station-postal-code"), text(".station-city")]))
        confirmed = node.select(".station-status strong")
        stations.append({
            "station_id": station_id, "name": name, "address": address,
            "postal_code": text(".station-postal-code"), "city": text(".station-city"),
            "region": region, "price_eur_per_liter": float(price[1].replace(",", ".")) if price else None,
            "price_reported_on": date_value(reported[1]) if reported else None,
            "last_confirmed_on": date_value(confirmed[-1].get_text()) if confirmed else None,
            "on_highway": text(".station-highway").split(":", 1)[-1].strip(),
            "lpg_mixture": text(".station-mixture").split(":", 1)[-1].strip(),
            "allowed_filling": text(".station-cylinders").split(":", 1)[-1].strip(),
            "features": text(".station-filter").split(),
            "operational": not bool(re.search(r"temporarily out of order|permanently closed|only leisure gas", name, re.I)),
            "latitude": None, "longitude": None, "coordinate_match": "unmatched",
            "source": "myLPG.eu", "source_url": source_url,
        })
    if not stations:
        raise ValueError(f"Region {region}: no station records found; refusing to publish an empty parse")
    return stations


def merge_stations(pois, records):
    addresses, names = defaultdict(list), defaultdict(list)
    for index, poi in enumerate(pois):
        addresses[normalize(poi["address"])].append(index)
        postal = re.search(r"\b\d{5}\b", poi["address"])
        names[(normalize(base_name(poi["name"])), postal[0] if postal else "")].append(index)
    used, merged = set(), {}
    for record in records:
        a = set(addresses.get(normalize(record["address"]), []))
        n = set(names.get((normalize(base_name(record["name"])), record["postal_code"]), []))
        candidates = a & n or (a if len(a) == 1 else n)
        if len(candidates) == 1:
            index = next(iter(candidates))
            record.update({k: pois[index][k] for k in ("latitude", "longitude")})
            record["coordinate_match"] = "exact_address" if index in a else "exact_name_postal_code"
            used.add(index)
        elif candidates:
            record["coordinate_match"] = "ambiguous"
        previous = merged.get(record["station_id"])
        if previous is None or (record["price_reported_on"] or "") > (previous["price_reported_on"] or ""):
            merged[record["station_id"]] = record
    for index, poi in enumerate(pois):
        if index in used:
            continue
        identity = f"{normalize(poi['name'])}:{poi['latitude']}:{poi['longitude']}"
        sid = "poi-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
        merged[sid] = dict(poi, station_id=sid, region=None, source="myLPG.eu", coordinate_match="poi_only",
                           price_eur_per_liter=None, price_reported_on=None, operational=not bool(
                               re.search(r"temporarily out of order|permanently closed|only leisure gas", poi["name"], re.I)))
    return sorted(merged.values(), key=lambda row: row["station_id"])


def public_record(record):
    clean = {k: v for k, v in record.items() if k != "source_url"}
    reported = clean.get("price_reported_on")
    clean["price_age_days"] = (datetime.now(timezone.utc).date() - datetime.fromisoformat(reported).date()).days if reported else None
    return clean


def write_catalog(directory, rows):
    (directory / "stations.json").write_text(json.dumps([public_record(r) for r in rows], ensure_ascii=False), encoding="utf8")
    columns = ["station_id", "name", "address", "region", "latitude", "longitude", "price_eur_per_liter", "price_reported_on", "coordinate_match", "operational"]
    with (directory / "stations.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    with sqlite3.connect(directory / "catalog.sqlite") as db:
        db.execute("CREATE TABLE stations (id TEXT PRIMARY KEY, latitude REAL, longitude REAL, payload TEXT NOT NULL)")
        db.executemany("INSERT INTO stations VALUES (?, ?, ?, ?)", [(r["station_id"], r.get("latitude"), r.get("longitude"), json.dumps(r, ensure_ascii=False)) for r in rows])
        db.execute("CREATE INDEX coordinates ON stations(latitude, longitude)")
        db.commit()


def current_path():
    pointer = settings.data_dir / "current.json"
    if not pointer.exists():
        raise ValueError("No catalog imported yet. Run refresh_lpg_data or Update all data first.")
    run_id = json.loads(pointer.read_text())["run_id"]
    if not re.fullmatch(r"[0-9TZ-]+-[a-f0-9]{8}", run_id):
        raise ValueError("Invalid current catalog pointer")
    return settings.data_dir / "archive" / run_id


def get_station(station_id):
    with sqlite3.connect(f"file:{current_path() / 'catalog.sqlite'}?mode=ro", uri=True) as db:
        row = db.execute("SELECT payload FROM stations WHERE id = ?", (station_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown station ID")
    return public_record(json.loads(row[0]))


def nearby(latitude, longitude, radius_km=50, sort_by="distance", limit=100, max_price_age_days=None, include_unavailable=False):
    coordinates(latitude, longitude)
    if not math.isfinite(radius_km) or not 0 < radius_km <= 2000 or not 1 <= limit <= 1000:
        raise ValueError("Radius must be >0 and <=2000 km; limit 1..1000")
    if sort_by not in ("distance", "price", "freshness"):
        raise ValueError("sort_by must be distance, price, or freshness")
    if max_price_age_days is not None and max_price_age_days < 0:
        raise ValueError("max_price_age_days must be nonnegative")
    lat_delta = math.degrees(radius_km / 6371.0088)
    # Latitude bounding-box preselection; Haversine provides the exact radius filter.
    with sqlite3.connect(f"file:{current_path() / 'catalog.sqlite'}?mode=ro", uri=True) as db:
        candidates = db.execute("SELECT payload FROM stations WHERE latitude BETWEEN ? AND ? AND longitude IS NOT NULL", (latitude - lat_delta, latitude + lat_delta)).fetchall()
    rows = []
    for (payload,) in candidates:
        record = public_record(json.loads(payload))
        if not include_unavailable and not record.get("operational", True):
            continue
        age = record["price_age_days"]
        if max_price_age_days is not None and (age is None or age > max_price_age_days):
            continue
        distance = haversine((latitude, longitude), (record["latitude"], record["longitude"]))
        if distance <= radius_km:
            record["distance_air_km"] = round(distance, 3)
            rows.append(record)
    if sort_by == "price":
        rows.sort(key=lambda r: (r.get("price_eur_per_liter") is None, r.get("price_eur_per_liter") or 0, r["distance_air_km"]))
    elif sort_by == "freshness":
        rows.sort(key=lambda r: (r["price_age_days"] is None, r["price_age_days"] if r["price_age_days"] is not None else math.inf, r["distance_air_km"]))
    else:
        rows.sort(key=lambda r: r["distance_air_km"])
    return {"source": "myLPG.eu", "prices_are_user_reported": True, "radius_km": radius_km,
            "sort_by": sort_by, "total_matches": len(rows), "stations": rows[:limit]}
