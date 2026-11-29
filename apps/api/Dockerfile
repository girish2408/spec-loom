# SpecLoom control plane (API) and worker share this image; they differ by command and by what is mounted/passed.
#   API    : no model keys, no cloud keys, no Docker socket.
#   Worker : holds credentials in its env; launches one sandbox container per task on the sandbox engine.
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
WORKDIR /app
COPY pyproject.toml README-pypi.md ./
COPY specloom ./specloom
RUN pip install ".[otel]"

USER specloom
RUN git config --global --add safe.directory '*'
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD curl -fsS http://localhost:8000/health || exit 1
CMD ["uvicorn", "specloom.main:app", "--host", "0.0.0.0", "--port", "8000"]
