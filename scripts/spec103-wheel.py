"""Compare the disposable CI installation with the pinned SearXNG wheel before import."""

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import sysconfig
import zipfile


def runtime_identity():
    abi = sysconfig.get_config_var("SOABI")
    if not isinstance(abi, str) or not abi.strip():
        raise RuntimeError("native Python SOABI is unavailable")
    with Path(sys.executable).resolve(strict=True).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"python": sys.version.split()[0], "python_soabi": abi, "python_sha256": digest,
            "module_root": str(Path(sysconfig.get_path("purelib")).resolve(strict=True))}


def verify_receipts(stage, wag_commit, migration_base):
    pin = json.loads((Path(__file__).resolve().parents[1] / "config/searxng/native-ci-artifact.json").read_text(encoding="utf-8"))
    expected = {**runtime_identity(), "wag_commit": wag_commit,
                "fork_commit": pin["fork_commit"], "wheel_sha256": pin["wheel_sha256"],
                "dependency_lock_sha256": pin["dependency_lock_sha256"]}
    migration_base = Path(migration_base).resolve(strict=True)
    for name in ("native-evidence.json", "native-ledger-migration.json"):
        receipt = json.loads((stage / name).read_text(encoding="utf-8"))
        fields = expected if name == "native-evidence.json" else {
            key: value for key, value in expected.items() if key != "module_root"}
        for field, value in fields.items():
            if receipt.get(field) != value:
                raise RuntimeError(f"{name} differs from CI runtime or artifact: {field}")
        module_root = Path(receipt.get("module_root", ""))
        if not module_root.is_absolute():
            raise RuntimeError(f"{name} has no absolute installed package path: module_root")
        if module_root.resolve(strict=False) != module_root:
            raise RuntimeError(f"{name} package path is not canonical: module_root")
        if name == "native-evidence.json":
            if module_root != Path(expected["module_root"]):
                raise RuntimeError(f"{name} install path differs from the active native venv: module_root")
        else:
            version = ".".join(receipt["python"].split(".")[:2])
            under_cross_uid_venv = any(
                parent.name == "runtime" and parent.parent.name.startswith("wag-native-cross-uid.") and
                parent.parent.parent == migration_base
                for parent in module_root.parents)
            if (module_root.name != "site-packages" or len(module_root.parts) < 4 or
                    module_root.parts[-3:-1] != ("lib", f"python{version}") or not under_cross_uid_venv):
                raise RuntimeError(
                    f"{name} install path is outside the pinned cross-UID Python {version} venv: module_root={module_root}")


def verify_wheel(wheel, expected_sha256):
    root = Path(sysconfig.get_path("purelib")).resolve(strict=True)
    with wheel.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
            raise RuntimeError("native wheel differs from the pinned review artifact")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            # pip regenerates RECORD with installation-specific launcher paths.
            # Check every other byte against the original archive, independent of RECORD.
            members = {name for name in archive.namelist() if not name.endswith(".dist-info/RECORD")}
            for name in members:
                installed = root / name
                if installed.resolve() != installed or not installed.is_file() or installed.read_bytes() != archive.read(name):
                    raise RuntimeError("installed SearXNG file differs from the pinned wheel")
    for package in ("searx", "wag_protection"):
        spec = importlib.util.find_spec(package)
        if spec is None or spec.origin != str(root / package / "__init__.py"):
            raise RuntimeError("native package resolves outside the wheel installation")
        # CI installs with --no-compile. Even -B interpreters can read bytecode.
        for path in (root / package).rglob("*"):
            if path.is_symlink() or (not path.is_dir() and path.relative_to(root).as_posix() not in members):
                raise RuntimeError("unexpected file in the installed native package")
    return len(members)


if __name__ == "__main__":
    verify_receipts(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
