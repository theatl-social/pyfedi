# syntax=docker/dockerfile:1.4
FROM python:3.13-slim-trixie AS builder

# Create python user
RUN useradd -m -s /bin/bash python

# Install system dependencies including gosu for privilege dropping
RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config \
    gcc \
    python3-dev \
    libpq-dev \
    curl \
    ca-certificates \
    procps \
    postgresql-client \
    bash \
    gosu \
    && rm -rf /var/lib/apt/lists/*

# supercronic runs the jobs in docker.cron when CRON=true (see entrypoint.sh).
# Unlike Debian's cron it passes the container's environment (DATABASE_URL etc.)
# to each job. Pinned by sha256; the sha1s match upstream PieFed's pins.
ARG TARGETARCH
ARG SUPERCRONIC_VERSION=v0.2.49
RUN curl -fsSLO "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-${TARGETARCH}" && \
    case "${TARGETARCH}" in \
      amd64) echo "a53ae236602c7338aba3fbaff40bda6300eae3b9fedb8261eb06cfe3724430c1  supercronic-linux-${TARGETARCH}" ;; \
      arm64) echo "02aa0cb229ba09050cba6638059dadb9eedc2276632ea43d6a57a2f8c1629dd5  supercronic-linux-${TARGETARCH}" ;; \
      *) echo "unsupported TARGETARCH=${TARGETARCH}" >&2; exit 1 ;; \
    esac | sha256sum -c - && \
    chmod +x "supercronic-linux-${TARGETARCH}" && \
    mv "supercronic-linux-${TARGETARCH}" /usr/local/bin/supercronic

# Install uv for fast dependency management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy dependency files first for better caching
COPY pyproject.toml uv.lock ./

# Install Python dependencies using uv (much faster than pip)
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY --chown=python:python . /app

WORKDIR /app

# The cron scripts (daily.sh, send_queue.sh, email_notifs.sh, ...) call a bare
# `flask`; their `source venv/bin/activate` is for bare-metal installs and is a
# no-op here. Put the project venv on PATH so they find it.
ENV PATH="/app/.venv/bin:$PATH"

# Install the project itself
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

RUN uv run pybabel compile -d app/translations || true

RUN chmod u+x ./entrypoint.sh
RUN chmod u+x ./entrypoint_celery.sh
RUN chmod u+x ./entrypoint_async.sh

EXPOSE 5000
ENV CRON="false"

LABEL org.opencontainers.image.authors="PeachPie"
LABEL org.opencontainers.image.source="https://github.com/theatl-social/pyfedi"
LABEL org.opencontainers.image.licenses="AGPL-3.0-or-later"
LABEL org.opencontainers.image.description="A Lemmy/Mbin alternative written in Python with Flask. PeachPie is a fork of PieFed (https://codeberg.org/rimu/pyfedi)."

HEALTHCHECK --interval=60s --retries=2 --timeout=10s CMD curl -ILfSs http://localhost:5000/health >/dev/null || exit 1

# Run as root for setup; entrypoint.sh drops to the python user via gosu
# (for gunicorn and, when CRON=true, supercronic)
ENTRYPOINT ["./entrypoint.sh"]
