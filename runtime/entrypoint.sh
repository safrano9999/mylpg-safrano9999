#!/bin/sh
set -eu
mkdir -p "${MYLPG_DATA_DIR:-/data}"
if [ "${MYLPG_WEBUI_ENABLED:-true}" != false ] && [ "${MYLPG_WEBUI_ENABLED:-true}" != 0 ]; then
    python3 -m uvicorn mylpg.web:app --host 0.0.0.0 --port 8080 &
fi
exec supergateway \
    --stdio 'python3 -m mylpg.mcp' \
    --outputTransport streamableHttp --stateful --sessionTimeout 1800000 \
    --port 8000 --streamableHttpPath /mcp --healthEndpoint /health --logLevel info
