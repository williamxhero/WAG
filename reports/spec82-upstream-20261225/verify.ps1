param([ValidateSet('2026.12.23-83df62b08','2026.12.25-06c57d66c','2026.12.25-9d6818d9a','2026.12.26-34c191342')][string]$Tag='2026.12.23-83df62b08')
# Requires PowerShell 7, gh and Docker. No service startup, host mount or container network.
$ErrorActionPreference = 'Stop'
$img='ghcr.io/searxng/searxng@sha256:1fa5cf15cee68f62cfd89b1a778e16f9177a02e39d5fc7c7674a311b2377688d'
$revision='83df62b08fba75f8bc54de31e44a105291cbd125'
if ($Tag -eq '2026.12.25-06c57d66c') {
    $img='ghcr.io/searxng/searxng@sha256:bf34fbca1118392f2385bfb4cacb4f0e429521fc5497cf7eb211105abf047c1a'
    $revision='06c57d66c1d1255c68b5c35dccd4a11dd9c7e8fc'
}
if ($Tag -eq '2026.12.25-9d6818d9a') {
    $img='ghcr.io/searxng/searxng@sha256:6a6f5cfa74aec62bf28a6d5a32464f40f21b2510794c84a80358739f499c5958'
    $revision='9d6818d9a54aaea9a11f0f47c67cc3e2574aa02e'
}
if ($Tag -eq '2026.12.26-34c191342') {
    $img='ghcr.io/searxng/searxng@sha256:2d5bd0f63c5be84fa0ee9aed4a6482078d1e0c3914c565e33cd788a4d87636e5'
    $revision='34c191342322802232b0769e07c3bf5c48e22a93'
}
$tree=gh api "repos/searxng/searxng/git/trees/${revision}?recursive=1" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $tree.truncated -or $tree.sha -ne $revision) {throw 'no complete source tree'}
$files=$tree.tree | Where-Object {$_.path -match '^searx/(settings.yml|.*\.py)$'}
$program=@'
import ast, hashlib, json, pathlib, sys, sysconfig
import yaml

if not __debug__:
    raise RuntimeError("assertions required")
paths = json.loads(sys.stdin.read())
actual = set(str(p) for p in pathlib.Path("searx").rglob("*.py"))
assert len(paths) == 363 and actual - paths.keys() == {"searx/version_frozen.py"}
inventory = {}
for s in sorted(paths):
    b = pathlib.Path(s).read_bytes()
    assert hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == paths[s], s
    inventory[s] = hashlib.sha256(b).hexdigest()
frozen = pathlib.Path("searx/version_frozen.py").read_bytes()
version = {
    x.targets[0].id: ast.literal_eval(x.value)
    for x in ast.parse(frozen).body
    if isinstance(x, ast.Assign)
}
assert version["DOCKER_TAG"] == sys.argv[1]
assert sysconfig.get_config_var("SOABI") == "cpython-314-x86_64-linux-gnu"
engines = [
    {k: e.get(k, False) for k in ["name", "engine", "disabled", "inactive"]}
    for e in yaml.safe_load(pathlib.Path("searx/settings.yml").read_bytes())["engines"]
    if e.get("engine")
    in [
        "baidu",
        "360search",
        "360search_videos",
        "sogou",
        "sogou_images",
        "sogou_videos",
        "sogou_wechat",
        "quark",
        "chinaso",
        "bing",
        "yandex",
        "naver",
    ]
]
assert len(engines) == 19 and all(e["disabled"] is True for e in engines)
assert [e["name"] for e in engines if e["inactive"]] == ["chinaso news"]
print(
    json.dumps(
        dict(
            python=sys.version.split()[0],
            abi=sysconfig.get_config_var("SOABI"),
            matched_python=len(paths) - 1,
            settings_sha256=inventory["searx/settings.yml"],
            inventory_sha256=hashlib.sha256(
                json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            version_frozen_sha256=hashlib.sha256(frozen).hexdigest(),
            tag=version["DOCKER_TAG"],
            engines=engines,
        )
    )
)
'@
$paths=@{}
foreach ($f in $files){$paths[$f.path]=$f.sha}
$result = ($paths | ConvertTo-Json -Compress) | docker run -i --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint /usr/local/searxng/.venv/bin/python $img -I -B -c $program $Tag
if ($LASTEXITCODE -ne 0) { throw 'Candidate image verification failed' }
$receipt = $result | ConvertFrom-Json
$receipt | Add-Member -NotePropertyName image -NotePropertyValue $img
$receipt | Add-Member -NotePropertyName revision -NotePropertyValue $revision
$receipt | ConvertTo-Json -Depth 5
