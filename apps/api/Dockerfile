# SpecLoom API + runner
FROM python:3.12-slim

# Coding-agent CLIs (Claude Code, Codex)
ARG INSTALL_HARNESS_CLIS=true
# Deployment + verification tools: docker CLI (local target), OpenTofu, k6, Railway CLI, Expo EAS CLI
ARG INSTALL_DEPLOY_TOOLS=true
# Cloud CLIs (large; enable the ones you deploy to)
ARG INSTALL_AZURE_CLI=false
ARG INSTALL_AWS_CLI=false
ARG INSTALL_GCLOUD=false
ARG K6_VERSION=0.54.0
ARG DOCKER_VERSION=27.3.1
ARG COMPOSE_VERSION=2.29.7

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 SPECLOOM_IN_DOCKER=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl gnupg unzip \
 && rm -rf /var/lib/apt/lists/*

RUN if [ "$INSTALL_HARNESS_CLIS" = "true" ] || [ "$INSTALL_DEPLOY_TOOLS" = "true" ]; then \
      curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
      && apt-get install -y --no-install-recommends nodejs && rm -rf /var/lib/apt/lists/*; \
    fi \
 && if [ "$INSTALL_HARNESS_CLIS" = "true" ]; then npm install -g @anthropic-ai/claude-code @openai/codex; fi \
 && if [ "$INSTALL_DEPLOY_TOOLS" = "true" ]; then npm install -g @railway/cli eas-cli; fi \
 && npm cache clean --force 2>/dev/null || true

RUN if [ "$INSTALL_DEPLOY_TOOLS" = "true" ]; then \
      ARCH="$(dpkg --print-architecture)"; \
      case "$ARCH" in amd64) DARCH=x86_64; KARCH=amd64;; arm64) DARCH=aarch64; KARCH=arm64;; *) exit 1;; esac; \
      curl -fsSL "https://download.docker.com/linux/static/stable/${DARCH}/docker-${DOCKER_VERSION}.tgz" \
        | tar -xz --strip-components=1 -C /usr/local/bin docker/docker \
      && mkdir -p /usr/local/lib/docker/cli-plugins \
      && curl -fsSL -o /usr/local/lib/docker/cli-plugins/docker-compose \
        "https://github.com/docker/compose/releases/download/v${COMPOSE_VERSION}/docker-compose-linux-${DARCH}" \
      && chmod +x /usr/local/lib/docker/cli-plugins/docker-compose \
      && curl -fsSL "https://github.com/grafana/k6/releases/download/v${K6_VERSION}/k6-v${K6_VERSION}-linux-${KARCH}.tar.gz" \
        | tar -xz --strip-components=1 -C /usr/local/bin "k6-v${K6_VERSION}-linux-${KARCH}/k6" \
      && curl -fsSL https://get.opentofu.org/install-opentofu.sh -o /tmp/tofu.sh \
      && sh /tmp/tofu.sh --install-method standalone --skip-verify && rm /tmp/tofu.sh; \
    fi

RUN if [ "$INSTALL_AZURE_CLI" = "true" ]; then curl -fsSL https://aka.ms/InstallAzureCLIDeb | bash; fi \
 && if [ "$INSTALL_AWS_CLI" = "true" ]; then \
      ARCH="$(uname -m)"; curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${ARCH}.zip" -o /tmp/aws.zip \
      && unzip -q /tmp/aws.zip -d /tmp && /tmp/aws/install && rm -rf /tmp/aws /tmp/aws.zip; \
    fi \
 && if [ "$INSTALL_GCLOUD" = "true" ]; then \
      curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | gpg --dearmor -o /usr/share/keyrings/gcloud.gpg \
      && echo "deb [signed-by=/usr/share/keyrings/gcloud.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
        > /etc/apt/sources.list.d/gcloud.list \
      && apt-get update && apt-get install -y --no-install-recommends google-cloud-cli && rm -rf /var/lib/apt/lists/*; \
    fi

RUN useradd --create-home --uid 10001 specloom
WORKDIR /app
COPY pyproject.toml ./
COPY specloom ./specloom
RUN pip install .

USER specloom
RUN git config --global --add safe.directory '*'
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD curl -fsS http://localhost:8000/health || exit 1
CMD ["uvicorn", "specloom.main:app", "--host", "0.0.0.0", "--port", "8000"]
