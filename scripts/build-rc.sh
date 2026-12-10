#!/usr/bin/env bash
# Rebuild with the recorded base and resolved Python package versions.
set -euo pipefail
cd "$(dirname "$0")/.."
ctx=$(mktemp -d)
trap 'rm -rf "$ctx"' EXIT
base=$(awk '{print $1}' artifacts/ek3/base.txt)
sed "1s|^FROM .*|FROM python@$base|" repairtrack/Dockerfile > "$ctx/Dockerfile"
cp repairtrack/.dockerignore "$ctx/"
cp -R repairtrack/app "$ctx/"
cp artifacts/ek3/requirements.txt "$ctx/requirements.txt"
docker build --platform linux/arm64 -t repairtrack:replay "$ctx"
docker run --rm --platform linux/arm64 repairtrack:replay python -m pip check
