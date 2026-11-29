# Release image: ghcr.io/<owner>/spec-loom — API + worker + the portal (served by the API at /) in one image.
# Used by `npx spec-loom up`. Build: docker build -t spec-loom .
FROM node:26-bookworm-slim AS portal
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web ./
RUN SPECLOOM_EXPORT=1 NEXT_PUBLIC_API_URL=/api npx next build

FROM python:3.12-slim
ARG DOCKER_VERSION=29.10.1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 SPECLOOM_IN_DOCKER=1
RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends git ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && ARCH="$(dpkg --print-architecture)"; case "$ARCH" in amd64) D=x86_64;; arm64) D=aarch64;; esac; \
    curl -fsSL "https://download.docker.com/linux/static/stable/${D}/docker-${DOCKER_VERSION}.tgz" \
    | tar -xz --strip-components=1 -C /usr/local/bin docker/docker
RUN useradd --create-home --uid 10001 specloom
WORKDIR /src
COPY apps/api/pyproject.toml apps/api/README-pypi.md apps/api/MANIFEST.in ./
COPY apps/api/specloom ./specloom
COPY packs ./specloom/_bundle/packs
COPY apps/sandbox/Dockerfile ./specloom/_bundle/sandbox/Dockerfile
COPY --from=portal /web/out ./specloom/_bundle/portal
RUN pip install ".[otel]" && cd / && rm -rf /src
WORKDIR /home/specloom
USER specloom
RUN git config --global --add safe.directory '*'
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD curl -fsS http://localhost:8000/health || exit 1
CMD ["uvicorn", "specloom.main:app", "--host", "0.0.0.0", "--port", "8000"]
