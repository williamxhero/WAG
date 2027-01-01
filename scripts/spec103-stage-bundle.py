"""Build a new offline SPEC103 bundle from a reviewed baseline and pinned fork wheel.

Run with /usr/bin/python3.12 -I -S -B. The output is local staging only.
"""
import argparse
import re
from email.parser import BytesParser
import base64
import csv
import hashlib
from importlib.metadata import PathDistribution
import json
from pathlib import Path
import sys
import zipfile

SITE = Path("runtime/lib/python3.12/site-packages")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(path, expected):
    data = path.read_bytes()
    if digest(data) != expected:
        raise ValueError(f"unexpected digest for {path.name}")
    return data


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def unpack(path, root):
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            if (name.startswith("/") or ".." in Path(name).parts or
                    str(Path(name)) != name.removesuffix("/") or ".data/" in name):
                raise ValueError(f"unsupported wheel member {name}")
            if not entry.is_dir():
                write(root / name, archive.read(entry))


def install_scripts(contract, wheel, root, files, python):
    # The indexed fork parses an immutable byte snapshot. Older pinned
    # installations still take a Path when rebuilding their launchers.
    payload = contract._wheel_payload(wheel.read_bytes() if hasattr(contract, "_verified_wheel") else wheel)
    records = [name for name in payload if name.endswith(".dist-info/RECORD")]
    record, = records
    dist = PathDistribution((root / record).parent)
    scripts = contract._wheel_console_launchers(payload, dist, python)
    # The isolated WAG adapter resolves unlisted dependency imports through
    # a manifest-pinned RECORD, including wheels without console scripts.
    if not scripts:
        files[record] = digest((root / record).read_bytes())
        return
    # Rebuild RECORD deterministically, leaving its own digest and size empty.
    rows = []
    for name, (path, contents) in scripts.items():
        write(path, contents)
        path.chmod(0o755)
        files[name] = digest(contents)
    for name in sorted(set(payload).union(scripts) - {record}):
        data = (root / name).read_bytes()
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        rows.append((name, "sha256=" + encoded, len(data)))
    with (root / record).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerows(rows)
        writer.writerow((record, "", ""))
    files[record] = digest((root / record).read_bytes())


def locked_dependencies(lock, directory, pin):
    """Resolve the complete pinned, hash-locked wheel set before staging."""
    data = checked(lock, pin["dependency_lock_sha256"]).decode("utf-8").replace("\r\n", "\n")
    requirements = {}
    for line in data.replace("\\\n", " ").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"([a-zA-Z0-9_.-]+)(?:\[[\w,.-]+\])?==([\w.+!-]+)((?:\s+--hash=sha256:[0-9a-f]{64})+)", line)
        if not match:
            raise ValueError("unsupported requirement in protection lock")
        key = re.sub(r"[-_.]+", "-", match[1]).lower()
        if key in requirements or key == "searxng":
            raise ValueError("duplicate or reserved dependency")
        requirements[key] = (match[2], set(re.findall(r"sha256:([0-9a-f]{64})", match[3])))
    versions, hashes = {}, {}
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix != ".whl":
            raise ValueError("unexpected dependency entry")
        parts = path.name.split("-")
        key = re.sub(r"[-_.]+", "-", parts[0]).lower()
        if len(parts) not in (5, 6) or key not in requirements or key in versions:
            raise ValueError(f"unexpected or duplicate dependency {path.name}")
        version, allowed = requirements[key]
        actual = digest(path.read_bytes())
        if parts[1] != version or actual not in allowed:
            raise ValueError(f"unapproved dependency {path.name}")
        with zipfile.ZipFile(path) as archive:
            metadata, = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
            fields = BytesParser().parsebytes(archive.read(metadata), headersonly=True)
            if re.sub(r"[-_.]+", "-", fields["Name"]).lower() != key or fields["Version"] != version:
                raise ValueError(f"dependency metadata mismatch {path.name}")
        versions[key] = version
        hashes[path.name] = actual
    if not versions or versions.keys() != requirements.keys():
        raise ValueError(f"incomplete dependency set {sorted(requirements.keys() - versions.keys())}")
    return versions, hashes


def apply_engine_review(manifest, pin, review, files):
    """Only replace reviewed engine hashes, preserving all operational profiles."""
    if (review["fork_commit"] != pin["fork_commit"]
            or review["baseline_registry_digest"] != manifest["registry_digest"]):
        raise ValueError("engine review identity mismatch")
    sources = review["sources"]
    if set(sources) != {entry["module"] for entry in manifest["registry"]}:
        raise ValueError("engine review coverage mismatch")
    for module, expected in sources.items():
        if not re.fullmatch("[0-9a-f]{64}", expected) or files.get(f"searx/engines/{module}.py") != expected:
            raise ValueError(f"engine review mismatch for {module}")
    for entry in manifest["registry"]:
        entry["source_digest"] = sources[entry["module"]]


def source_inventory(baseline_files, wheel, root):
    """Retain required paths and pin new protection modules from the reviewed wheel."""
    paths = {key for key in baseline_files if key.startswith(("searx/", "wag_protection/"))}
    with zipfile.ZipFile(wheel) as archive:
        paths.update(key for key in archive.namelist()
                     if key.startswith("wag_protection/") and key.endswith(".py"))
    return {key: digest((root / key).read_bytes()) for key in sorted(paths)}


def check_version(version, commit):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("invalid fork commit")
    short = commit[:7]
    # PEP 440 normalizes an all-numeric local segment to an integer.
    local = str(int(short)) if short.isdigit() else short
    if version.partition("+")[2] != local:
        raise ValueError("wheel version differs from fork commit")


def direct_route(manifest, pair, json_digest):
    prior, replacement = pair
    if ((manifest["registry_digest"], manifest["config_digest"]) != prior
            or json_digest(manifest["registry"]) != prior[0]):
        raise ValueError("unreviewed route baseline")
    rows = list(manifest["registry"])
    index, = [i for i, row in enumerate(rows) if row["engine"] == "chinaso news"]
    profile = rows[index]["profile"]
    if profile["live_hold"] is not False or "proxy_digest" in profile:
        raise ValueError("unexpected ChinaSo profile")
    rows[index] = dict(rows[index], profile=dict(profile, proxy_digest=json_digest({})))
    if json_digest(rows) != replacement[0]:
        raise ValueError("unreviewed route replacement")
    manifest.update(registry=rows, registry_digest=replacement[0], config_digest=replacement[1])


def stage_additions(manifest, review, reviewed_pairs, json_digest, root, files):
    """Extend a pinned registry without changing existing profiles or holds."""
    prior = (manifest["registry_digest"], manifest["config_digest"])
    additions = review["additions"]
    # Existing adapters can change in the same reviewed wheel. Require both
    # digests and keep the original manifest intact until every check passes.
    updates = review.get("source_updates", {})
    if not isinstance(updates, dict) or updates.keys() - {row["engine"] for row in manifest["registry"]}:
        raise ValueError("unknown engine source update")
    retained = []
    for row in manifest["registry"]:
        if row["engine"] in updates:
            change = updates[row["engine"]]
            if (not isinstance(change, dict) or set(change) != {"previous", "replacement"}
                    or change["previous"] != row["source_digest"] or change["replacement"] == change["previous"]):
                raise ValueError("invalid engine source update")
            row = dict(row, source_digest=change["replacement"])
        retained.append(row)
    rows = sorted(retained + additions, key=lambda row: row["engine"])
    replacement = (json_digest(rows), review["config_digest"])
    names = tuple(sorted(row["engine"] for row in additions))
    if (not names or json_digest(manifest["registry"]) != prior[0]
            or reviewed_pairs.get((prior, replacement)) != names
            or len({row["engine"] for row in rows}) != len(rows)):
        raise ValueError("unreviewed engine addition")
    inventory = {}
    for row in rows:
        module = row["module"]
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", module) and not (
                module == row["engine"] == "360search" and row["domestic"] is True):
            raise ValueError("invalid engine module")
        relative = f"searx/engines/{module}.py"
        actual = digest((root / relative).read_bytes())
        if actual != row["source_digest"] or files.get(relative, actual) != actual:
            raise ValueError(f"engine source mismatch for {module}")
        inventory[relative] = actual
    files.update(inventory)
    manifest.update(registry=rows, registry_digest=replacement[0], config_digest=replacement[1])


def text_only_config(manifest, reviewed_pairs):
    """Keep the expanded ledger identity while restoring the previous configuration."""
    target = manifest["registry_digest"], manifest["config_digest"]
    matches = [prior for prior, candidate in reviewed_pairs if candidate == target]
    if len(matches) != 1:
        raise ValueError("no unique reviewed text-only configuration")
    manifest["config_digest"] = matches[0][1]


def build(args):
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
        raise RuntimeError("use isolated Python with -I -S -B")
    manifest = json.loads(checked(args.baseline / "review.json", args.baseline_sha256))
    pin = json.loads(args.pin.read_bytes())
    python = Path(manifest["python_executable"])
    checked(python, manifest["python_digest"])
    if python != Path(sys.executable).resolve() or manifest["mode"] != "production":
        raise ValueError("baseline runtime mismatch")
    old, = [name for name in manifest["wheels"] if name.startswith("searxng-")]
    name = args.wheel.name
    if not name.startswith("searxng-") or not name.endswith(".whl"):
        raise ValueError("expected a SearXNG wheel")
    version = name.split("-")[1]
    check_version(version, pin["fork_commit"])
    # Verify the pinned archive before creating any output. Stage these same
    # bytes even if the input path changes while dependencies are checked.
    candidate = checked(args.wheel, pin["wheel_sha256"])
    if (args.dependency_lock is None) != (args.dependency_dir is None):
        raise ValueError("supply both dependency lock and wheel directory")
    if args.dependency_lock is not None:
        manifest["distributions"], manifest["wheels"] = locked_dependencies(
            args.dependency_lock, args.dependency_dir, pin)
    else:
        del manifest["wheels"][old]
    manifest["wheels"][name] = pin["wheel_sha256"]
    manifest["fork_commit"] = pin["fork_commit"]
    manifest["distributions"]["searxng"] = version
    args.output.mkdir()
    root = args.output.resolve() / SITE
    files = {}
    wheels = []
    for filename, expected in sorted(manifest["wheels"].items()):
        if Path(filename).name != filename or not filename.endswith(".whl"):
            raise ValueError("invalid wheel filename")
        relative = "review_wheels/" + filename
        source = args.dependency_dir / filename if args.dependency_dir is not None else args.baseline / SITE / relative
        target = root / relative
        write(target, candidate if filename == name else checked(source, expected))
        files[relative] = expected
        unpack(target, root)
        wheels.append(target)
    sys.path.insert(0, str(root))
    from wag_protection import contract
    if args.chinaso_direct:
        from wag_protection.source_revision import CHINASO_ROUTE
        direct_route(manifest, CHINASO_ROUTE, contract.json_digest)
    for wheel in wheels:
        install_scripts(contract, wheel, root, files, python)
    files.update(source_inventory(manifest["files"], root / "review_wheels" / name, root))
    if args.engine_additions is not None:
        from wag_protection.source_revision import REVIEWED_ADDITIONS
        stage_additions(manifest, json.loads(args.engine_additions.read_bytes()), REVIEWED_ADDITIONS,
                        contract.json_digest, root, files)
        if args.text_only:
            text_only_config(manifest, REVIEWED_ADDITIONS)
    if args.engine_review is not None:
        if args.dependency_lock is None:
            raise ValueError("engine upgrade requires locked dependencies")
        if contract.json_digest(manifest["registry"]) != manifest["registry_digest"]:
            raise ValueError("baseline registry mismatch")
        apply_engine_review(manifest, pin, json.loads(args.engine_review.read_bytes()), files)
        manifest["registry_digest"] = contract.json_digest(manifest["registry"])
    manifest["files"] = files
    manifest["module_root"] = str(root)
    manifest["artifact_digest"] = contract.json_digest({k: manifest[k] for k in contract.ARTIFACT_FIELDS})
    contract.validate_manifest(manifest, manifest["root"], "production")
    data = contract.canonical_json(manifest).encode()
    write(args.output / "review.json", data)
    # Only the absolute location changes. Validate again at destination
    # before activation. The staged review remains independently usable.
    target = Path("/opt/wag-searxng/artifacts") / manifest["artifact_digest"] / SITE
    projected = dict(manifest, module_root=str(target))
    target_data = contract.canonical_json(projected).encode()
    write(args.output / "target-review.json", target_data)
    print(json.dumps(dict(artifact=manifest["artifact_digest"], manifest=digest(data),
                          target_manifest=digest(target_data),
                          wheels=len(wheels), launchers=sum(k.startswith("review_launchers/") for k in files))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("baseline_sha256")
    parser.add_argument("pin", type=Path)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dependency-lock", type=Path)
    parser.add_argument("--dependency-dir", type=Path)
    review = parser.add_mutually_exclusive_group()
    review.add_argument("--engine-review", type=Path)
    review.add_argument("--engine-additions", type=Path,
                        help="JSON with additions and config_digest pinned by the reviewed fork")
    review.add_argument("--chinaso-direct", action="store_true",
                        help="stage the pinned ChinaSo-only direct route on the reviewed baseline")
    parser.add_argument("--prior-config", "--text-only", dest="text_only", action="store_true",
                        help="stage a compatible rollback with the expanded registry and prior settings")
    args = parser.parse_args()
    if args.text_only and args.engine_additions is None:
        parser.error("--text-only requires --engine-additions")
    build(args)
