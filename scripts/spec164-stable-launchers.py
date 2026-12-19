"""Bind installed console-launcher RECORD rows to a digest-root package tree."""

import argparse
import base64
import configparser
import csv
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re


SCRIPT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
ARTIFACT_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
PYTHON_ABI = re.compile(r"python3\.\d+\Z")


def _validate_layout(module_root, scripts_root):
    """Require the documented sibling artifact and launcher-runtime layout."""
    if (len(module_root.parents) < 6
            or module_root.name != "site-packages"
            or not PYTHON_ABI.fullmatch(module_root.parent.name)
            or module_root.parents[1].name != "lib"
            or module_root.parents[2].name != "runtime"
            or not ARTIFACT_DIGEST.fullmatch(module_root.parents[3].name)
            or module_root.parents[4].name != "artifacts"):
        raise ValueError("module root must be below artifacts/<digest>/runtime/lib/pythonX.Y/site-packages")
    if (len(scripts_root.parents) < 3
            or scripts_root.name != "bin"
            or not ARTIFACT_DIGEST.fullmatch(scripts_root.parent.name)
            or scripts_root.parents[1].name != "launcher-runtimes"
            or scripts_root.parents[2] != module_root.parents[5]):
        raise ValueError("scripts root must be a versioned launcher runtime beside artifacts")


def _console_scripts(entry_points):
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    try:
        parser.read_string(entry_points.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, configparser.Error) as error:
        raise ValueError(f"invalid entry points file: {entry_points}") from error
    if parser.defaults():
        raise ValueError(f"unsupported entry point defaults: {entry_points}")
    if not parser.has_section("console_scripts"):
        return set()
    names = set(parser.options("console_scripts"))
    if any(SCRIPT_NAME.fullmatch(name) is None for name in names):
        raise ValueError(f"invalid console script name: {entry_points}")
    return names


def _record_rows(record):
    try:
        with record.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ValueError(f"invalid installed RECORD: {record}") from error
    if not rows or any(len(row) != 3 for row in rows):
        raise ValueError(f"invalid installed RECORD: {record}")
    names = [row[0] for row in rows]
    if len(names) != len(set(names)):
        raise ValueError(f"duplicate installed RECORD row: {record}")
    return rows


def _verify_record_payload(row, payload, record):
    name, digest, size = row
    expected = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode("ascii").rstrip("=")
    if digest != expected or size != str(len(payload)):
        raise ValueError(f"launcher RECORD digest or size mismatch: {record} {name}")


def rewrite_launcher_records(module_root, scripts_root):
    """Rewrite only console-launcher RECORD paths and retain their byte pins.

    ``module_root`` is the final digest-root site-packages directory. The
    scripts may live in a stable, separately pinned launcher runtime. Their
    relative RECORD path is independent of the digest directory name when
    both paths share the same installation parent.
    """
    module_root = Path(module_root).resolve(strict=True)
    scripts_root = Path(scripts_root).resolve(strict=True)
    if not module_root.is_dir() or not scripts_root.is_dir():
        raise ValueError("module and scripts roots must be directories")
    _validate_layout(module_root, scripts_root)

    updated = 0
    for entry_points in sorted(module_root.glob("*.dist-info/entry_points.txt")):
        names = _console_scripts(entry_points)
        if not names:
            continue
        record = entry_points.with_name("RECORD")
        if not record.is_file() or record.is_symlink():
            raise ValueError(f"missing regular installed RECORD: {record}")
        rows = _record_rows(record)
        positions = {}
        for index, row in enumerate(rows):
            basename = PurePosixPath(row[0]).name
            if basename in names:
                positions.setdefault(basename, []).append(index)

        for name in sorted(names):
            matches = positions.get(name, [])
            if len(matches) != 1:
                raise ValueError(f"expected one RECORD row for console script {name}: {record}")
            target = scripts_root / name
            if target.is_symlink() or not target.is_file() or target.resolve(strict=True).parent != scripts_root:
                raise ValueError(f"missing regular console launcher: {target}")
            row = rows[matches[0]]
            _verify_record_payload(row, target.read_bytes(), record)
            row[0] = os.path.relpath(target, module_root).replace(os.sep, "/")

        buffer = io.StringIO(newline="")
        csv.writer(buffer, lineterminator="\n").writerows(rows)
        record.write_text(buffer.getvalue(), encoding="utf-8", newline="")
        updated += len(names)
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module-root", required=True, type=Path)
    parser.add_argument("--scripts-root", required=True, type=Path)
    args = parser.parse_args()
    print(rewrite_launcher_records(args.module_root, args.scripts_root))


if __name__ == "__main__":
    main()
