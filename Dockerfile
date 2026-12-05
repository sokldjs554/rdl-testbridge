FROM ghcr.io/astral-sh/uv:0.9.18 AS uv
FROM python:3.12-slim-trixie
COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends git iverilog ghdl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=ca_bundle \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi && \
    uv sync --frozen --no-install-project
COPY . .
RUN --mount=type=secret,id=ca_bundle \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi && \
    uv sync --frozen && useradd --create-home --uid 10001 bridge && install -d -o bridge -g bridge /home/bridge/state && chown -R bridge /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
USER bridge
CMD ["rdl-testbridge", "--help"]
