# SpecLoom API + runner
FROM python:3.12-slim

ARG INSTALL_HARNESS_CLIS=true
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl \
 && if [ "$INSTALL_HARNESS_CLIS" = "true" ]; then \
      curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
      && apt-get install -y --no-install-recommends nodejs \
      && npm install -g @anthropic-ai/claude-code @openai/codex \
      && npm cache clean --force; \
    fi \
 && rm -rf /var/lib/apt/lists/*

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
