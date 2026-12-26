"""Build a new offline SPEC103 bundle from a reviewed baseline and pinned fork wheel.

Run with /usr/bin/python3.12 -I -S -B. The output is local staging only.
"""
import argparse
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
    payload = contract._wheel_payload(wheel)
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
    if not version.endswith("+" + pin["fork_commit"][:7]):
        raise ValueError("wheel version differs from fork commit")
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
        source = args.wheel if filename == name else args.baseline / SITE / relative
        target = root / relative
        write(target, checked(source, expected))
        files[relative] = expected
        unpack(target, root)
        wheels.append(target)
    sys.path.insert(0, str(root))
    from wag_protection import contract
    for wheel in wheels:
        install_scripts(contract, wheel, root, files, python)
    for relative in manifest["files"]:
        if relative.startswith(("searx/", "wag_protection/")):
            files[relative] = digest((root / relative).read_bytes())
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
    build(parser.parse_args())
