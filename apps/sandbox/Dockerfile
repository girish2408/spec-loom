# SpecLoom task sandbox: every agent task and every gate command runs in a throw-away container of this image.
# It holds tools only — never credentials. The worker passes each task only the env vars its role needs.
FROM node:26-bookworm-slim

ARG INSTALL_AZURE_CLI=false
ARG INSTALL_AWS_CLI=false
ARG INSTALL_GCLOUD=false
ARG K6_VERSION=0.54.0           # bump together with the SHA-256 pins below
ARG TOFU_VERSION=1.13.10
# Code-analysis toolchain (packs/standards.yaml lists these; the framework-health workflow proposes upgrades)
ARG GITLEAKS_VERSION=8.21.2
ARG TRIVY_VERSION=0.69.3
ARG OSV_SCANNER_VERSION=1.9.1
ARG SYFT_VERSION=1.17.0
ARG HADOLINT_VERSION=2.12.0

RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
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
RUN npm install -g @anthropic-ai/claude-code @openai/codex @google/gemini-cli@0.71.1 @github/copilot@1.0.117 \
    @railway/cli eas-cli && npm cache clean --force
# Cursor CLI ships only through an install script, so it is not baked in: use it with local agents (docs/specs/signin.md).
RUN pip3 install --no-cache-dir --break-system-packages checkov schemathesis pytest ruff semgrep "bandit[sarif]" pip-audit
# SAST/SCA/secrets/SBOM/Dockerfile linters as static binaries (amd64 + arm64). Each download is checked against the
# release's published SHA-256 before it is installed. Never pin Trivy 0.69.4-0.69.6 (CVE-2026-33634 supply-chain attack).
RUN set -eux; ARCH="$(dpkg --print-architecture)"; case "$ARCH" in amd64) GL=x64;; arm64) GL=arm64;; esac; \
    cd /tmp; base="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}"; \
    curl -fsSLO "$base/gitleaks_${GITLEAKS_VERSION}_linux_${GL}.tar.gz"; curl -fsSLO "$base/gitleaks_${GITLEAKS_VERSION}_checksums.txt"; \
    sha256sum -c --ignore-missing "gitleaks_${GITLEAKS_VERSION}_checksums.txt"; \
    tar -xzf "gitleaks_${GITLEAKS_VERSION}_linux_${GL}.tar.gz" -C /usr/local/bin gitleaks; rm -f /tmp/gitleaks*; gitleaks version
RUN set -eux; ARCH="$(dpkg --print-architecture)"; case "$ARCH" in amd64) TV=64bit;; arm64) TV=ARM64;; esac; \
    cd /tmp; base="https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}"; \
    curl -fsSLO "$base/trivy_${TRIVY_VERSION}_Linux-${TV}.tar.gz"; curl -fsSLO "$base/trivy_${TRIVY_VERSION}_checksums.txt"; \
    sha256sum -c --ignore-missing "trivy_${TRIVY_VERSION}_checksums.txt"; \
    tar -xzf "trivy_${TRIVY_VERSION}_Linux-${TV}.tar.gz" -C /usr/local/bin trivy; rm -f /tmp/trivy*; trivy --version
RUN set -eux; ARCH="$(dpkg --print-architecture)"; \
    cd /tmp; base="https://github.com/google/osv-scanner/releases/download/v${OSV_SCANNER_VERSION}"; \
    curl -fsSLO "$base/osv-scanner_linux_${ARCH}"; curl -fsSLO "$base/osv-scanner_SHA256SUMS"; \
    sha256sum -c --ignore-missing osv-scanner_SHA256SUMS; \
    install -m 0755 "osv-scanner_linux_${ARCH}" /usr/local/bin/osv-scanner; rm -f /tmp/osv-scanner*; osv-scanner --version
RUN set -eux; ARCH="$(dpkg --print-architecture)"; \
    cd /tmp; base="https://github.com/anchore/syft/releases/download/v${SYFT_VERSION}"; \
    curl -fsSLO "$base/syft_${SYFT_VERSION}_linux_${ARCH}.tar.gz"; curl -fsSLO "$base/syft_${SYFT_VERSION}_checksums.txt"; \
    sha256sum -c --ignore-missing "syft_${SYFT_VERSION}_checksums.txt"; \
    tar -xzf "syft_${SYFT_VERSION}_linux_${ARCH}.tar.gz" -C /usr/local/bin syft; rm -f /tmp/syft*; syft version
RUN set -eux; ARCH="$(dpkg --print-architecture)"; case "$ARCH" in amd64) HL=x86_64;; arm64) HL=arm64;; esac; \
    cd /tmp; base="https://github.com/hadolint/hadolint/releases/download/v${HADOLINT_VERSION}"; \
    curl -fsSLO "$base/hadolint-Linux-${HL}"; curl -fsSLO "$base/hadolint-Linux-${HL}.sha256"; \
    sha256sum -c "hadolint-Linux-${HL}.sha256"; \
    install -m 0755 "hadolint-Linux-${HL}" /usr/local/bin/hadolint; rm -f /tmp/hadolint*; hadolint --version
# k6 and OpenTofu: exact versions, SHA-256 pinned here (not read from the download server), no install scripts
RUN set -eux; ARCH="$(dpkg --print-architecture)"; cd /tmp; \
    case "$ARCH" in \
      amd64) K6_SHA=c7f03434854f837b6790ee81572e4b0f955241974c79a43cbb9f8d0fef069589; \
             TOFU_SHA=f606b6117ee03177374806d56d580bde7b512aff69f86d2b9f3148dced4ca375;; \
      arm64) K6_SHA=6be08e8578af0ca79ce7d5f8f6e1adb4cae080d6752a342295260fe246655b1f; \
             TOFU_SHA=9dcdabf93c5209feaa35a7bb6d41f4d71b0880c4c4dfaf275d612f5b6facc28a;; \
      *) echo "unsupported architecture $ARCH"; exit 1;; \
    esac; \
    curl -fsSLo k6.tgz "https://github.com/grafana/k6/releases/download/v${K6_VERSION}/k6-v${K6_VERSION}-linux-${ARCH}.tar.gz"; \
    printf "%s  k6.tgz\n" "$K6_SHA" > k6.sha; sha256sum -c k6.sha; \
    tar -xzf k6.tgz --strip-components=1 -C /usr/local/bin "k6-v${K6_VERSION}-linux-${ARCH}/k6"; \
    curl -fsSLo tofu.tgz "https://github.com/opentofu/opentofu/releases/download/v${TOFU_VERSION}/tofu_${TOFU_VERSION}_linux_${ARCH}.tar.gz"; \
    printf "%s  tofu.tgz\n" "$TOFU_SHA" > tofu.sha; sha256sum -c tofu.sha; \
    tar -xzf tofu.tgz -C /usr/local/bin tofu; \
    rm -f k6.tgz tofu.tgz k6.sha tofu.sha; k6 version; tofu version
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
