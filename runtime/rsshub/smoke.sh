#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
unset COMPOSE_PROFILES
project="wag141-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
dc() { docker compose --env-file /dev/null -p "$project" -f compose.yaml "$@"; }

test "$(dc config --services)" = offline
dc --profile reviewed config --format json | python3 -I -B verify.py
if [[ ${1:-} == --config-only && $# == 1 ]]; then exit 0; fi
test "$#" = 0
dc pull offline
cleanup() { dc down --timeout 10 --volumes; }
trap cleanup EXIT
dc up --no-build --pull never --wait --wait-timeout 90 offline
id=$(dc ps -q offline)
ref=$(dc config --images)
image=$(docker image inspect -f '{{.Id}}' "$ref")
actual=$(docker inspect -f '{{.Image}}' "$id")
state=$(docker inspect -f '{{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}} {{len .Mounts}} {{.State.Health.Status}}' "$id")
printf 'Resolved %s, container %s, network/ports/mounts/health %s\n' "$image" "$actual" "$state"
# Docker image stores can identify this platform image by its manifest or config.
config=sha256:8585f4b5448f1939f25f3adc834c33049e1dd2d8f761836884c3138f27c91780
[[ "$image" == "$config" || "$image" == "${ref##*@}" ]]
[[ "$actual" == "$image" ]]
test "$state" = 'none 0 0 healthy'
python3 -I -B catalog.py
python3 -I -B catalog.py --handlers
python3 -I -B yicai.py
python3 -I -B yicai.test.py
python3 -I -B cctv-index.test.py
python3 -I -B cctv-feed.test.py
python3 -I -B cctv-feed.py
python3 -I -B cctv-broadcast.py
python3 -I -B cctv-broadcast.test.py
python3 -I -B news-sample.test.py
python3 -I -B news-sample.py
python3 -I -B government-smoke.py
docker run --rm -i --pull never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --entrypoint node "$ref" --input-type=module - < policy-route.test.mjs
dc exec -T offline node --input-type=module <<'JS'
import assert from 'node:assert/strict';
import { chromium } from 'patchright';
const response = await fetch('http://127.0.0.1:1200/healthz', {redirect: 'error'});
assert.equal(response.status, 200);
assert.equal((await response.text()).trim(), 'ok');
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage();
  await page.setContent('<h1>离线订阅验收</h1>');
  assert.equal(await page.locator('h1').textContent(), '离线订阅验收');
  console.log({health: response.status, chromium: browser.version(), node: process.version});
} finally {
  await browser.close();
}
JS
