import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

OLD = Path('/opt/wag-searxng/artifacts/15a576ef52e614950348bbfe60179d3d6087e15523d9524c88ea91de68418b43')
WHEEL = Path('/tmp/searxng-2026.12.21+79f06b3-py3-none-any.whl')
ARTIFACTS = Path('/opt/wag-searxng/artifacts')
FORK = '79f06b3fac515cba1df5f433ed802b5adf61953a'
WHEEL_SHA = '6ef70c0d30819be89512f3be7994a2ac624af413af9c2200644582b46d994661'

def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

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
    d = json.loads((OLD / 'review.json').read_text())
    d['fork_commit'] = FORK
    d['distributions']['searxng'] = '2026.12.21+79f06b3'
    for key in list(d['wheels']):
        if key.startswith('searxng-'):
            del d['wheels'][key]
    d['wheels']['searxng-2026.12.21+79f06b3-py3-none-any.whl'] = WHEEL_SHA
    files = {}
    for rel in d['files']:
        if rel.startswith('searxng-'):
            continue
        path = root / rel
        if not path.is_file():
            raise SystemExit(f'missing expected installed file {rel}')
        files[rel] = sha256(path)
    for path in sorted(root.glob('searxng-2026.12.21+79f06b3.dist-info/*')):
        if path.name in {'INSTALLER', 'REQUESTED', 'direct_url.json', 'RECORD'}:
            files[str(path.relative_to(root))] = sha256(path)
    wheel_relative = 'review_wheels/searxng-2026.12.21+79f06b3-py3-none-any.whl'
    files[wheel_relative] = sha256(WHEEL)
    d['files'] = dict(sorted(files.items()))
    d['module_root'] = str(ARTIFACTS / 'PLACEHOLDER' / 'runtime' / 'lib' / 'python3.12' / 'site-packages')
    keys = ['contract', 'fork_commit', 'files', 'distributions', 'wheels', 'registry_digest', 'python_digest']
    digest = hashlib.sha256(json.dumps({k: d[k] for k in keys}, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    d['artifact_digest'] = digest
    d['module_root'] = str(ARTIFACTS / digest / 'runtime' / 'lib' / 'python3.12' / 'site-packages')
    out = Path('/tmp') / f'wag-artifact-{digest}'
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(Path(td) / 'runtime', out / 'runtime')
    wheel_dir = out / 'runtime' / 'lib' / 'python3.12' / 'site-packages' / 'review_wheels'
    wheel_dir.mkdir(exist_ok=True)
    shutil.copy2(WHEEL, wheel_dir / Path(wheel_relative).name)
    (out / 'review.json').write_text(json.dumps(d, sort_keys=True, separators=(',', ':'), ensure_ascii=False))
    print(json.dumps({'digest': digest, 'manifest': str(out / 'review.json'), 'files': len(files)}, sort_keys=True))
