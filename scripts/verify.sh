#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=${OUT:-artifacts/run}
mkdir -p "$out"
out=$(cd "$out" && pwd)
tmp=$(mktemp -d "$PWD/artifacts/tmp.XXXXXX")
cid=
cleanup() {
  if [[ -n "$cid" ]]; then docker rm -f "$cid" >/dev/null; fi
  rm -f "$tmp/image.tar"
  rmdir "$tmp"
}
trap cleanup EXIT
id=$(docker image inspect -f '{{.Id}}' "${IMAGE:-repairtrack:ek3}")
{
  git rev-parse HEAD
  git status --short -- repairtrack/app repairtrack/tests repairtrack/Dockerfile repairtrack/requirements.txt
  date -u
  docker image inspect -f '{{.Id}} {{.Os}}/{{.Architecture}} user={{.Config.User}}' "$id"
  docker run --rm "$id" python -V
} > "$out/candidate.txt"
docker run --rm "$id" python -m pip freeze --all > "$out/requirements.txt"
docker run --rm --network none -v "$PWD/repairtrack/tests:/app/tests:ro" "$id" \
  python -m pytest -vv -p no:cacheprovider tests > "$out/tests.txt"
cid=$(docker run -d --network none "$id")
for i in {1..30}; do
  docker exec "$cid" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2)" 2>/dev/null && break
  sleep 1
done
export REPAIRTRACK_SEED_PASSWORD=$(openssl rand -hex 24)
docker exec -e REPAIRTRACK_SEED_PASSWORD "$cid" python -m app.seed >/dev/null
docker exec -i -e REPAIRTRACK_SEED_PASSWORD "$cid" python - < scripts/dast.py > "$out/dast.jsonl"
unset REPAIRTRACK_SEED_PASSWORD
docker save "$id" -o "$tmp/image.tar"
tar -xOf "$tmp/image.tar" manifest.json > "$out/manifest.json"
scan() {
  docker run --rm -v rt-db:/root/.cache/trivy -v "$tmp:/input:ro" -v "$out:/reports" aquasec/trivy:0.69.3 "$@"
}
scan image --input /input/image.tar --format cyclonedx --offline-scan --skip-db-update > "$out/sbom.cdx.json"
scan fs --scanners vuln --format json /reports/requirements.txt > "$out/sca.json"
scan image --input /input/image.tar --scanners vuln --format json > "$out/image.json"
scan --version > "$out/trivy.txt"
