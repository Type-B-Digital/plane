# Type B: the team's shared Plane MCP server, run next to Plane. See README.md next to this file.
# Same Python as Plane's API image.
FROM python:3.12.12-alpine

# LOG_PAYLOADS: keep work item content out of the server's logs (the module also defaults it to false).
ENV LOG_PAYLOADS=false \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml ./
COPY typeb_plane_mcp ./typeb_plane_mcp
RUN pip install . && adduser -S -D -H -u 10001 mcp

USER mcp
EXPOSE 8211
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8211/healthz', timeout=3)"

CMD ["typeb-plane-mcp-http"]
