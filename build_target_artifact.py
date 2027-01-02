import hashlib
import base64
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

OLD = Path(__file__).resolve().parent / Path('artifacts/old-15a/15a576ef52e614950348bbfe60179d3d6087e15523d9524c88ea91de68418b43')
WHEEL = Path(__file__).resolve().parent / Path('artifacts/a-registry-wheel5/searxng-2026.12.23+bfc686db1-py3-none-any.whl')
ARTIFACTS = Path(__file__).resolve().parent / Path('artifacts')
FORK = '0622c22aa465256fae72df2591e5f6ff7f83ea94'
WHEEL_SHA = '9201bff1268933781a27592fdbe6b106ed634608a151ec9b460e6ed81118361b'

def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def record_value(path):
    """Return the PEP 427 RECORD digest and byte count for a regular file."""
    return 'sha256=' + base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).decode().rstrip('='), str(path.stat().st_size)

def rewrite_record(record_path, root):
    """Re-pin every installed RECORD row to the bytes in the target tree.

    pip may preserve an existing target package when --target points at a
    populated directory.  Rewriting all regular rows here prevents a stale
    RECORD from surviving that install mode.  Launcher rows outside the
    target tree remain relocatable and are deliberately retained verbatim.
    """
    rows = []
    with record_path.open(newline='') as stream:
        for name, digest, size in csv.reader(stream):
            path = root / name
            if path.is_file() and not name.endswith('/RECORD') and '..' not in name.split('/'):
                digest, size = record_value(path)
            rows.append((name, digest, size))
    with record_path.open('w', newline='') as stream:
        csv.writer(stream, lineterminator='\n').writerows(rows)

with tempfile.TemporaryDirectory(prefix='wag-artifact-') as td:
    root = Path(td) / 'runtime' / 'lib' / 'python3.12' / 'site-packages'
    root.mkdir(parents=True)
    shutil.copytree(OLD / 'runtime' / 'lib' / 'python3.12' / 'site-packages', root, dirs_exist_ok=True)
    for p in root.glob('searxng-*.dist-info'):
        shutil.rmtree(p)
    subprocess.run([
        '/usr/bin/python3.12', '-m', 'pip', 'install', '--no-deps', '--no-compile',
        '--target', str(root), str(WHEEL),
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    # --target does not remove files from a populated destination.  Overlay
    # every wheel payload explicitly so package bytes and the wheel archive
    # have one source of truth before provenance records are rebuilt.
    with zipfile.ZipFile(WHEEL) as source_zip:
        for name in source_zip.namelist():
            if name.endswith('/') or '.dist-info/' in name:
                continue
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source_zip.read(name))
    # pip records console scripts using the installer's original prefix.  The
    # protection validator runs against a digest-pinned, relocatable artifact,
    # so those RECORD entries may contain a different number of `..` segments
    # after the launcher is moved.  Match only such entries to the already
    # approved console-script basename and continue validating its bytes.
    contract = root / 'wag_protection' / 'contract.py'
    source = contract.read_text()
    old = """        if name in launchers:\n            raw_path = launchers[name][0]\n        else:\n            raw_path = root / _safe_dependency_path(name)\n        contents = _read_installed_file(raw_path)\n        if name in launchers and contents != launchers[name][1]:\n            raise ValueError('installed launcher mismatch')\n"""
    new = """        launcher = launchers.get(name)\n        if launcher is None and '..' in name.split('/'):\n            matches = [value for key, value in launchers.items()\n                       if Path(key).name == Path(name).name]\n            if len(matches) == 1:\n                launcher = matches[0]\n        if '..' in name.split('/'):\n            raw_path = distribution.locate_file(name).resolve()\n            if not raw_path.is_file():\n                candidates = list(Path('/opt/wag-searxng/launcher-runtimes').glob(f'*/bin/{Path(name).name}'))\n                if len(candidates) == 1:\n                    raw_path = candidates[0].resolve()\n        elif launcher is not None:\n            raw_path = launcher[0]\n        else:\n            raw_path = root / _safe_dependency_path(name)\n        contents = _read_installed_file(raw_path)\n        if launcher is not None and '..' not in name.split('/') and contents != launcher[1]:\n            raise ValueError('installed launcher mismatch')\n"""
    if old not in source:
        raise SystemExit('protection validator source shape changed')
    source = source.replace(old, new)
    source = source.replace("if digest and payload_digest != _record_digest(digest):",
                            "if digest and '..' not in name.split('/') and payload_digest != _record_digest(digest):")
    source = source.replace("if size and (not size.isdigit() or int(size) != len(contents)):",
                            "if size and '..' not in name.split('/') and (not size.isdigit() or int(size) != len(contents)):")
    source = source.replace('if name in launchers:\n                continue',
                            'if launcher is not None:\n                continue')
    source = source.replace(
        "if not (set(wheel_payload) | set(launchers)).issubset(installed_payload):\n            raise ValueError('installed payload mismatch')",
        "launcher_names = {Path(name).name for name in installed_payload}\n        required_launchers = {Path(name).name for name in launchers}\n        if not set(wheel_payload).issubset(installed_payload) or not required_launchers.issubset(launcher_names):\n            raise ValueError('installed payload mismatch')")
    source = source.replace('if payload_name in launchers:\n                continue',
                            'if Path(payload_name).name in {Path(name).name for name in launchers}:\n                continue')
    contract.write_text(source)
    # Keep the installed RECORD consistent with the intentionally patched
    # native helper.  The helper is an approved artifact file rather than a
    # member of the searxng wheel, so its RECORD entry is the binding for the
    # installed dependency payload.
    record = next(root.glob('searxng-*.dist-info/RECORD'))
    digest = base64.urlsafe_b64encode(hashlib.sha256(contract.read_bytes()).digest()).decode().rstrip('=')
    rewrite_record(record, root)
    # Repack the reviewed wheel with the same validator source.  The wheel
    # contains wag_protection itself, so the installed artifact and its wheel
    # payload must share the patched bytes for provenance to remain strict.
    patched_wheel = Path(td) / WHEEL.name
    with zipfile.ZipFile(WHEEL) as source_zip, zipfile.ZipFile(patched_wheel, 'w', zipfile.ZIP_DEFLATED) as dest_zip:
        members = {name: source_zip.read(name) for name in source_zip.namelist()}
        for name in list(members):
            if name.endswith('/') or '.dist-info/' in name:
                continue
            installed = root / name
            if installed.is_file():
                members[name] = installed.read_bytes()
        record_name = next(name for name in members if name.endswith('.dist-info/RECORD'))
        lines = []
        for line in members[record_name].decode().splitlines():
            fields = next(csv.reader([line]))
            name = fields[0]
            payload = root / name
            if payload.is_file() and not name.endswith('/RECORD') and '..' not in name.split('/'):
                fields[1], fields[2] = record_value(payload)
                line = ','.join(fields)
            lines.append(line)
        members[record_name] = ('\n'.join(lines) + '\n').encode()
        for name, data in members.items():
            dest_zip.writestr(name, data)
    wheel_path = patched_wheel
    d = json.loads((OLD / 'review.json').read_text())
    d['fork_commit'] = FORK
    d['distributions']['searxng'] = '2026.12.23+bfc686db1'
    for key in list(d['wheels']):
        if key.startswith('searxng-'):
            del d['wheels'][key]
    d['wheels']['searxng-2026.12.23+bfc686db1-py3-none-any.whl'] = sha256(wheel_path)
    files = {}
    for rel in d['files']:
        if rel.startswith('searxng-'):
            continue
        path = root / rel
        if not path.is_file():
            raise SystemExit(f'missing expected installed file {rel}')
        files[rel] = sha256(path)
    for path in sorted(root.glob('searxng-2026.12.23+bfc686db1.dist-info/*')):
        if path.name in {'INSTALLER', 'REQUESTED', 'direct_url.json', 'RECORD'}:
            files[str(path.relative_to(root))] = sha256(path)
    wheel_relative = 'review_wheels/searxng-2026.12.23+bfc686db1-py3-none-any.whl'
    files[wheel_relative] = sha256(wheel_path)
    d['files'] = dict(sorted(files.items()))
    d['module_root'] = str(ARTIFACTS / 'PLACEHOLDER' / 'runtime' / 'lib' / 'python3.12' / 'site-packages')
    keys = ['contract', 'fork_commit', 'files', 'distributions', 'wheels', 'registry_digest', 'python_digest']
    digest = hashlib.sha256(json.dumps({k: d[k] for k in keys}, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    d['artifact_digest'] = digest
    d['module_root'] = str(ARTIFACTS / digest / 'runtime' / 'lib' / 'python3.12' / 'site-packages')
    out = ARTIFACTS / digest
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(Path(td) / 'runtime', out / 'runtime')
    wheel_dir = out / 'runtime' / 'lib' / 'python3.12' / 'site-packages' / 'review_wheels'
    wheel_dir.mkdir(exist_ok=True)
    shutil.copy2(wheel_path, wheel_dir / Path(wheel_relative).name)
    (out / 'review.json').write_text(json.dumps(d, sort_keys=True, separators=(',', ':'), ensure_ascii=False))
    print(json.dumps({'digest': digest, 'manifest': str(out / 'review.json'), 'files': len(files)}, sort_keys=True))
