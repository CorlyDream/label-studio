# syntax=docker/dockerfile:1
ARG PYTHON_VERSION=3.14
ARG UV_VERSION=0.13
ARG BUN_VERSION=1.3

################################ Overview
# Label Studio (open source) image. Build context: the repository root.
# Stages:
#   uv                pinned uv binary
#   frontend-builder  frontend assets (Bun, Debian; only its output is copied)
#   venv-builder      Python venv and static files (Debian slim)
#   production        Debian slim runtime + app
#
# Stay on Debian slim (x86-64-v1 baseline) rather than upstream Rocky Linux 10
# (which requires x86-64-v3 / AVX2 and aborts at glibc startup on older CPUs
# such as Intel Ivy Bridge).
#
# label-studio-sdk is a git-pinned dependency in pyproject.toml/uv.lock
# (maintained by the monorepo sync); uv fetches it during the build.

################################ Stage: uv
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

################################ Stage: frontend-builder
FROM --platform=${BUILDPLATFORM} oven/bun:${BUN_VERSION}-slim AS frontend-builder
ENV BUILD_NO_SERVER=true \
    BUILD_NO_HASH=true \
    BUILD_NO_CHUNKS=true \
    BUILD_MODULE=true \
    NODE_ENV=production \
    NODE_OPTIONS="--max-old-space-size=4096"

WORKDIR /label-studio/web

RUN apt-get update && \
    apt-get install -y --no-install-recommends git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY web/package.json \
     web/bun.lock \
     ./
RUN --mount=type=cache,target=/root/.bun/install/cache,id=bun-install-cache-lso,sharing=locked \
    bun install --frozen-lockfile --prefer-offline

COPY web ./
# Target path for django-manifest-plugin → label_studio/core/static/js/manifest.json (collectstatic input).
RUN mkdir -p /label-studio/label_studio/core/static/js
COPY pyproject.toml ../pyproject.toml
# Builds only (vite), installs nothing: no cache mount needed.
RUN timeout --verbose --kill-after=15s 10m bun run build

################################ Stage: venv-builder
# OpenCV ships manylinux (glibc) wheels, not musllinux wheels. Debian slim
# keeps manylinux wheel resolution fast while supporting x86-64-v1/v2 CPUs.
FROM python:${PYTHON_VERSION}-slim-bookworm AS venv-builder

# Every LSO dependency ships a manylinux wheel or is pure Python, so no compiler.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_CACHE_DIR="/.uv-cache" \
    UV_PROJECT_ENVIRONMENT="/label-studio/.venv" \
    UV_LINK_MODE="copy" \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_BUILD_PACKAGE=opencv-python-headless \
    PATH="/label-studio/.venv/bin:$PATH"

# git: uv fetches the git-pinned label-studio-sdk.
RUN apt-get update && \
    apt-get install -y --no-install-recommends git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /label-studio

# Phase 1: deps from manifests only, cached until pyproject/uv.lock change.
COPY pyproject.toml uv.lock README.md ./

ARG INCLUDE_DEV=false
# Per-arch uv cache.
ARG TARGETARCH

RUN --mount=type=cache,target=/.uv-cache,id=uv-cache-lso-bookworm-${TARGETARCH},sharing=shared \
    if [ "$INCLUDE_DEV" = "true" ]; then \
        uv sync --frozen --no-install-project --group test --extra uwsgi; \
    else \
        uv sync --frozen --no-install-project --no-dev --extra uwsgi; \
    fi

# Phase 2: the project.
COPY label_studio ./label_studio

# Vite emits these in frontend-builder; collectstatic must see them before STATIC_ROOT is populated.
COPY --from=frontend-builder /label-studio/label_studio/core/static/js/manifest.json ./label_studio/core/static/js/manifest.json
COPY --from=frontend-builder /label-studio/label_studio/core/static/js/sw.js ./label_studio/core/static/js/sw.js
COPY --from=frontend-builder /label-studio/label_studio/core/static/js/sw.js.map ./label_studio/core/static/js/sw.js.map

RUN --mount=type=cache,target=/.uv-cache,id=uv-cache-lso-bookworm-${TARGETARCH},sharing=shared \
    if [ "$INCLUDE_DEV" = "true" ]; then \
        uv sync --frozen --group test --extra uwsgi; \
    else \
        uv sync --frozen --no-dev --extra uwsgi; \
    fi

RUN DJANGO_SETTINGS_MODULE=core.settings.label_studio python3 ./label_studio/manage.py collectstatic --no-input

# Drop third-party test suites. Runtime modules such as django.test and numpy.testing stay.
RUN cd .venv/lib/python3*/site-packages && \
    find . -mindepth 2 -type d -name tests -prune -exec rm -rf {} + && \
    rm -rf Cryptodome/SelfTest joblib/test sniffio/_tests test testing

################################### Stage: production
FROM python:${PYTHON_VERSION}-slim-bookworm AS production

ENV LS_DIR=/label-studio \
    HOME=/label-studio \
    LABEL_STUDIO_BASE_DATA_DIR=/label-studio/data \
    OPT_DIR=/opt/heartex/instance-data/etc \
    PATH="/label-studio/.venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=core.settings.label_studio \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LANG=C.UTF-8

# Runtime packages:
# - nginx, bash, ca-certificates, tzdata, wget, procps: server & entrypoint scripts.
# - libexpat1: pyuwsgi links libexpat.
# - libglib2.0-0, libgomp1, libpcre2-8-0: OpenCV / native wheels / nginx PCRE2.
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    libexpat1 \
    libglib2.0-0 \
    libgomp1 \
    libpcre2-8-0 \
    nginx \
    procps \
    tzdata \
    wget \
    && rm -rf /var/lib/apt/lists/*

# OpenShift arbitrary UID support
RUN chmod g=u /etc/passwd /var/run && \
    mkdir -p $LS_DIR $LABEL_STUDIO_BASE_DATA_DIR $OPT_DIR && \
    chown -R 1001:0 $LS_DIR $LABEL_STUDIO_BASE_DATA_DIR $OPT_DIR /var/log/nginx /etc/nginx && \
    chmod -R g=u $LS_DIR $LABEL_STUDIO_BASE_DATA_DIR $OPT_DIR /var/log/nginx /etc/nginx

WORKDIR $LS_DIR

COPY --chown=1001:0 deploy/default.conf /etc/nginx/nginx.conf

COPY --chown=1001:0 LICENSE LICENSE
COPY --chown=1001:0 licenses licenses
COPY --chown=1001:0 deploy deploy

# venv and app code (large layer), then frontend
COPY --chown=1001:0 --from=venv-builder     /label-studio          $LS_DIR
COPY --chown=1001:0 --from=frontend-builder /label-studio/web/dist $LS_DIR/web/dist

ARG COMMIT_VERSION=N/A
ARG COMMIT_BRANCH=N/A
ARG COMMIT_MESSAGE=N/A
ARG COMMIT_DATE=N/A
ARG COMMIT_SHA=N/A

ENV COMMIT_VERSION=${COMMIT_VERSION} \
    COMMIT_BRANCH=${COMMIT_BRANCH} \
    COMMIT_MESSAGE=${COMMIT_MESSAGE} \
    COMMIT_DATE=${COMMIT_DATE} \
    COMMIT_SHA=${COMMIT_SHA}
RUN echo "info = {'message': '${COMMIT_MESSAGE}', 'commit': '${COMMIT_SHA}', 'date': '${COMMIT_DATE}', 'branch': '${COMMIT_BRANCH}', 'version': '${COMMIT_VERSION}'}" > $LS_DIR/label_studio/core/version_.py

USER 1001

# Check native wheels, uWSGI, and nginx config as the runtime user.
RUN python -c "import cv2; import pyarrow" && uwsgi --version && \
    mkdir -p /tmp/nginx-check && cp /etc/nginx/nginx.conf /tmp/nginx-check/nginx.conf && \
    echo "resolver 127.0.0.1;" > /tmp/nginx-check/resolv.conf && \
    nginx -t -c /tmp/nginx-check/nginx.conf && rm -rf /tmp/nginx-check /tmp/*_temp /tmp/nginx.pid

EXPOSE 8080

ENTRYPOINT ["./deploy/docker-entrypoint.sh"]
CMD ["label-studio"]
