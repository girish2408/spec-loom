# SpecLoom task sandbox: every agent task and every gate command runs in a throw-away container of this image.
# It holds tools only — never credentials. The worker passes each task only the env vars its role needs.
FROM node:22-bookworm-slim

ARG INSTALL_AZURE_CLI=false
ARG INSTALL_AWS_CLI=false
ARG INSTALL_GCLOUD=false
ARG K6_VERSION=0.54.0
# Code-analysis toolchain (packs/standards.yaml lists these; the framework-health workflow proposes upgrades)
ARG GITLEAKS_VERSION=8.21.2
ARG TRIVY_VERSION=0.57.1
ARG OSV_SCANNER_VERSION=1.9.1
ARG SYFT_VERSION=1.17.0
ARG HADOLINT_VERSION=2.12.0

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git gnupg unzip python3 python3-pip python3-venv make g++ \
 && rm -rf /var/lib/apt/lists/*

# Docker CLI + compose plugin (client only). Only deploy steps to "This computer" are given an engine to talk to.
RUN install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" \
    > /etc/apt/sources.list.d/docker.list \
 && apt-get update && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
 && rm -rf /var/lib/apt/lists/*

# Coding agents + deploy/verify tools
RUN npm install -g @anthropic-ai/claude-code @openai/codex @railway/cli eas-cli && npm cache clean --force
RUN pip3 install --no-cache-dir --break-system-packages checkov schemathesis pytest ruff semgrep "bandit[sarif]" pip-audit
# SAST/SCA/secrets/SBOM/Dockerfile linters as static binaries (amd64 + arm64)
RUN set -eux; ARCH="$(dpkg --print-architecture)"; \
    case "$ARCH" in amd64) GL=x64; TV=64bit; GO=amd64; HL=x86_64;; arm64) GL=arm64; TV=ARM64; GO=arm64; HL=arm64;; esac; \
    curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${GL}.tar.gz" \
      | tar -xz -C /usr/local/bin gitleaks; \
    curl -fsSL "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-${TV}.tar.gz" \
      | tar -xz -C /usr/local/bin trivy; \
    curl -fsSL -o /usr/local/bin/osv-scanner \
      "https://github.com/google/osv-scanner/releases/download/v${OSV_SCANNER_VERSION}/osv-scanner_linux_${GO}"; \
    curl -fsSL "https://github.com/anchore/syft/releases/download/v${SYFT_VERSION}/syft_${SYFT_VERSION}_linux_${GO}.tar.gz" \
      | tar -xz -C /usr/local/bin syft; \
    curl -fsSL -o /usr/local/bin/hadolint \
      "https://github.com/hadolint/hadolint/releases/download/v${HADOLINT_VERSION}/hadolint-Linux-${HL}"; \
    chmod +x /usr/local/bin/osv-scanner /usr/local/bin/hadolint; \
    gitleaks version && trivy --version && osv-scanner --version && syft version && hadolint --version
RUN ARCH="$(dpkg --print-architecture)" \
 && curl -fsSL "https://github.com/grafana/k6/releases/download/v${K6_VERSION}/k6-v${K6_VERSION}-linux-${ARCH}.tar.gz" \
    | tar -xz --strip-components=1 -C /usr/local/bin "k6-v${K6_VERSION}-linux-${ARCH}/k6" \
 && curl -fsSL https://get.opentofu.org/install-opentofu.sh -o /tmp/tofu.sh \
 && sh /tmp/tofu.sh --install-method standalone --skip-verify && rm /tmp/tofu.sh
RUN if [ "$INSTALL_AZURE_CLI" = "true" ]; then curl -fsSL https://aka.ms/InstallAzureCLIDeb | bash; fi \
 && if [ "$INSTALL_AWS_CLI" = "true" ]; then \
      curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m).zip" -o /tmp/aws.zip \
      && unzip -q /tmp/aws.zip -d /tmp && /tmp/aws/install && rm -rf /tmp/aws /tmp/aws.zip; fi \
 && if [ "$INSTALL_GCLOUD" = "true" ]; then \
      curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | gpg --dearmor -o /usr/share/keyrings/gcloud.gpg \
      && echo "deb [signed-by=/usr/share/keyrings/gcloud.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
         > /etc/apt/sources.list.d/gcloud.list \
      && apt-get update && apt-get install -y --no-install-recommends google-cloud-cli && rm -rf /var/lib/apt/lists/*; fi

RUN useradd --create-home --home-dir /home/sandbox --uid 10001 sandbox
USER 10001
WORKDIR /work
