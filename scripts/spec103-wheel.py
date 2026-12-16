"""Compare the disposable CI installation with the pinned SearXNG wheel before import."""

import hashlib
import importlib.util
from pathlib import Path
import sysconfig
import zipfile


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
