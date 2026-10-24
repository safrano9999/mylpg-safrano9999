# myLPG Safrano9999 — App & MCP

Self-hosted LPG station search for Germany. A complete fetch combines the official myLPG POI CSV with all 16 regional price lists. Search the local catalog by coordinates and radius; keep user-reported prices, report dates and data age together.

The runtime is the original Supergateway 4.1.0 image, with Node.js 26.12.1 and Python 3.15.1 installed directly. There is no virtual environment. Supergateway exposes the Python MCP server as stateful Streamable HTTP on internal port **8000**. The optional FastAPI WebUI listens on **8080**.

## Persistent data

Mount one named volume at `/data`, for example `mylpg-safrano9999-data:/data:Z`.

```text
/data/
  current.json                  pointer to the current successful fetch
  fetch_status.json             progress or error from the latest update
  archive/<UTC timestamp-id>/
    raw/                        original CSV ZIP, index and 16 regional HTML pages
    stations.json               normalized station records without URLs
    stations.csv                clean table without a URL column
    catalog.sqlite              searchable local snapshot
    manifest.json               source statuses, fetch timestamps and counts
  failed/<UTC timestamp-id>/    incomplete sources and error manifest
```

Every successful fetch gets an immutable snapshot. Older fetches remain archived; nothing is automatically pruned. A full update publishes its pointer only after all sources parse and the new SQLite catalog is complete. A failed or partial update preserves the previous current catalog. A cross-process file lock prevents simultaneous updates from the WebUI and MCP.

Coordinates are matched conservatively by normalized address or unique station name plus postal code. Ambiguous and unmatched rows are marked; coordinates are not guessed. POI-only stations remain available with missing prices represented as `null`.

## Configuration

Run `./setup.sh` or `./config.sh`. The shared configurator uses `env.example`, `config.conf_example` and `container.example`, including default presets and repeatable New/Skip `ADDITIONAL_LINE` settings. On the development host `config.sh` is a hardlink to `SCRIPTS/safrano9999/config/config.sh`; a normal Git clone contains the same script as a regular file.

With the default name, configuration produces `mylpg-safrano9999.env`, `mylpg-safrano9999_config.conf`, `mylpg-safrano9999_container.conf` and the Quadlet/Compose files. Keep published ports blank and add `Network=core` as an additional line for internal access. `Pull=never` is the default additional setting. Pull images exclusively through Smart1.

Settings include the data directory, source origin, expected region count, request delay, timeout/retries, HTTP transport (`httpx` or `curl_cffi`), and optional LiteLLM routing credentials. No Google or Waze key is required for local searches.

## Use

- WebUI: `http://mylpg-safrano9999:8080/`
- MCP: `http://mylpg-safrano9999:8000/mcp`
- MCP health: `http://mylpg-safrano9999:8000/health`
- Full update: WebUI **Update all data**, MCP `refresh_lpg_data`, or `podman exec mylpg-safrano9999 python3 -m mylpg refresh`
- Status: MCP `get_data_status` or `podman exec mylpg-safrano9999 python3 -m mylpg status`

Updates happen only when explicitly requested; searches do not trigger downloads. The WebUI and MCP have no inbound authentication and are intended for the private container network behind an authenticated gateway. The update tool description requires explicit user instruction.

## MCP tools

| Tool | Purpose |
| --- | --- |
| `find_lpg_nearby` | Local radius search; sort by air distance, price or latest report |
| `distance_air_km` | Deterministic Haversine straight-line distance |
| `get_lpg_station` | One local station and its data quality |
| `get_data_status` | Current import, source status and archives |
| `refresh_lpg_data` | Explicit full update with archival |
| `distance_road_km` | Actual road distance and time via Google or Waze in LiteLLM |
| `rank_lpg_by_road_distance` | Locally shortlist stations, then route up to 20 candidates |

Routing uses `MYLPG_LITELLM_URL`, `MYLPG_LITELLM_BEARER`, `MYLPG_GOOGLE_SERVER_ID` and/or `MYLPG_WAZE_SERVER_ID`. The key's active LiteLLM selection must enable the corresponding provider. Provider failures remain errors; road kilometers are never approximated from straight-line distance. Google traffic behavior comes from the Google MCP configuration. A matrix or route request can consume the provider's API quota.

## Baremetal

Install Python 3.15.1 and the pinned `requirements.txt` directly. Use a writable `MYLPG_DATA_DIR`, such as `./data`. Set variables in `.env` or inject them into the process:

```sh
python3 -m pip install -r requirements.txt
MYLPG_DATA_DIR=./data python3 -m mylpg refresh
MYLPG_DATA_DIR=./data python3 -m uvicorn mylpg.web:app --host 127.0.0.1 --port 8080
MYLPG_DATA_DIR=./data python3 -m mylpg.mcp
```

The last command uses stdio and reserves stdout for MCP. Supergateway is needed only when wrapping that transport as HTTP.

## Data provenance

Station locations and user-reported prices come from myLPG.eu. Fetch timestamps do not mean prices were reported at that time. The source generally supplies a price date without a time; the app preserves that precision and reports age in days. Missing prices and missing report dates stay missing. Source URLs are retained internally for traceability but are excluded from the station table and normalized exports.

The official POI download describes personal-use availability. The site's separate terms restrict automated extraction; technical availability and robots.txt are not a license. Review the source's current terms and obtain any necessary authorization for your use. No source data is embedded in this repository or the image. The fetcher checks robots.txt and does not attempt challenge solving or access-control bypasses.

## Builds

The private image is `ghcr.io/safrano9999/mylpg-safrano9999:latest`, with additional `YYYY.M.N` release tags. Build recipes and workflows are maintained in `SCRIPTS/githubactions/mylpg-safrano9999` and synced into `.github/`. Builds and container tests run only on GitHub-hosted Actions runners. Tests cover source parsing, conservative POI matching, radius filters, clean exports, archived full updates and retaining the previous catalog after failures. No local image builds or test containers are used.
