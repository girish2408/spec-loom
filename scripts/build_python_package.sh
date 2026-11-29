#!/usr/bin/env bash
# Build the pip package (spec-loom): the API + worker + CLI, with the portal, packs and sandbox Dockerfile inside.
#   scripts/build_python_package.sh            -> apps/api/dist/spec_loom-<version>-py3-none-any.whl (+ sdist)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUNDLE="$ROOT/apps/api/specloom/_bundle"

echo "→ Exporting the portal (static files, API at /api)"
(cd "$ROOT/apps/web" && { [ -d node_modules ] || npm ci --no-audit --no-fund; } && rm -rf out \
  && SPECLOOM_EXPORT=1 NEXT_PUBLIC_API_URL=/api npx next build >/dev/null)

echo "→ Bundling portal, packs and sandbox"
rm -rf "$BUNDLE" && mkdir -p "$BUNDLE"
cp -R "$ROOT/apps/web/out" "$BUNDLE/portal"
cp -R "$ROOT/packs" "$BUNDLE/packs"
mkdir -p "$BUNDLE/sandbox" && cp "$ROOT/apps/sandbox/Dockerfile" "$BUNDLE/sandbox/Dockerfile"
cp "$ROOT/README-pypi.md" "$ROOT/apps/api/README-pypi.md"

echo "→ Building wheel and sdist"
cd "$ROOT/apps/api" && rm -rf dist build && python -m build --wheel --sdist --outdir dist >/dev/null
ls -1 dist
