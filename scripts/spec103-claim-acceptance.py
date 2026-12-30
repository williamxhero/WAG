"""Exercise the WAG read-only CLI with an installed candidate wheel, offline."""

import io
import json
import runpy
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path


HERE = Path(__file__).resolve().parent
native = runpy.run_path(str(HERE / "spec103-native-acceptance.py"))
wheel_checks = runpy.run_path(str(HERE / "spec103-wheel.py"))


def inspect_claim(path, manifest, release_id, expected):
    root = Path(manifest["root"])

    def files():
        return {p.relative_to(root): native["digest"](p) for p in root.rglob("*") if p.is_file()}

    before = files()
    result = subprocess.run([
        sys.executable, "-I", "-S", "-B", HERE / "searxng-protection-state.py", "reconcile-release-claim",
        "--synthetic", "--manifest", path, "--manifest-digest", native["digest"](path),
        "--root", root, "--release-id", release_id,
    ], capture_output=True, timeout=10)
    if Path("ledger.sqlite") not in before or files() != before:
        raise RuntimeError("inspection changed the fixture ledger or its supporting files")
    response = json.loads(result.stdout, object_pairs_hook=wheel_checks["unique_fields"])
    if expected is None:
        if result.returncode != 1 or response != {"error": True, "reason": "release_consumed"}:
            raise RuntimeError(f"unexpected missing-claim response: {response.get('reason')}")
        return
    result.check_returncode()
    state, used, evidence = expected
    claim = response["release_claim"]
    wheel_checks["require_fields"](response, enabled=True)
    wheel_checks["require_fields"](response["descriptor"], **{
        key: manifest[key] for key in ("artifact_digest", "config_digest", "registry_digest")})
    wheel_checks["require_fields"](claim, release_id=release_id, state=state, ingress_used=used,
                                  evidence_state=evidence, boot_matches=True)
    age = claim["age_s"]
    if evidence == "valid":
        if type(age) not in (int, float) or not 0 <= age <= 60:
            raise RuntimeError("fresh completion lacks a bounded age")
    elif age is not None:
        raise RuntimeError("unfinished claim has a completion age")


def exercise(path):
    import wag_protection as api

    manifest = json.loads(path.read_bytes())
    store = api.open_store(manifest["root"], manifest=manifest, mode="synthetic")
    artifact, config = manifest["artifact_digest"], manifest["config_digest"]
    inspect_claim(path, manifest, "0" * 32, None)

    def scenario(release_id, consume, finish):
        receipt = store.claim_release(release_id, artifact, config, time.monotonic() + 9)
        if isinstance(receipt, api.Refusal):
            raise RuntimeError(receipt.reason)
        inspect_claim(path, manifest, release_id, ("claimed", False, "absent"))

        def operation():
            if consume and store.consume_release_ingress(release_id, artifact, config) is not True:
                raise RuntimeError("fixture ingress not consumed")
            if not finish:
                raise RuntimeError("simulated interruption")
            return {
                "version": 2, "release_id": release_id, "artifact_digest": artifact, "config_digest": config,
                "checked_at": "2026-12-01T00:00:00+00:00", "age_s": 0,
                "search": {"status": "passed", "result_count": 2, "responsive_engine_count": 2,
                           "protection_status": "complete", "quality_evidence_digest": "b" * 64, "reason": None},
                "egress": {"status": "passed", "reason": None},
            }

        outcome = store.run_release_check(receipt, operation)
        if finish:
            if not isinstance(outcome, dict) or outcome.get("release_id") != release_id:
                raise RuntimeError("fixture did not complete")
            inspect_claim(path, manifest, release_id, ("complete", True, "valid"))
        else:
            if getattr(outcome, "reason", None) != "evidence_unknown":
                raise RuntimeError("interruption did not remain unknown")
            inspect_claim(path, manifest, release_id, ("unknown", consume, "absent"))

    scenario("1" * 32, False, False)
    scenario("2" * 32, True, False)
    scenario("3" * 32, True, True)
    # A newer public snapshot must not be attributed to an earlier attempt.
    inspect_claim(path, manifest, "2" * 32, ("unknown", True, "absent"))
    return manifest["artifact_digest"]


def main(fork, wheel, output, commit, wheel_sha):
    native["require_loopback"]()
    native["run"]("git", "-C", HERE, "ls-files", "--error-unmatch", Path(__file__).name,
                  stdout=subprocess.DEVNULL)
    native["run"]("git", "-C", HERE, "diff", "--quiet", "HEAD", "--", ".")
    if native["git_head"](fork) != commit:
        raise RuntimeError("unexpected claim candidate")
    native["run"]("git", "-C", fork, "diff", "--quiet", "HEAD", "--")
    count = wheel_checks["verify_wheel"](wheel, wheel_sha)
    with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
        path = native["create_fixture"](fork, wheel, Path(folder).resolve())
        manifest_digest = native["digest"](path)
        artifact = exercise(path)
    output.write_text(json.dumps({
        "scope": "offline-synthetic", "wag_commit": native["git_head"](HERE),
        "fork_commit": commit, "fork_tree": native["git_head"](fork, "HEAD^{tree}"),
        "wheel_sha256": wheel_sha, "verified_wheel_files": count, "artifact_digest": artifact,
        "dependency_lock_sha256": native["digest"](fork / "requirements-protection.lock"),
        "manifest_sha256": manifest_digest, "ledger_unchanged_on_inspection": True,
        "absent_refused": True, "claimed": True, "interrupted_before_ingress": True,
        "interrupted_after_ingress": True, "fresh_complete": True, "historical_claim_isolated": True,
        **wheel_checks["runtime_identity"](),
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:3]), Path(sys.argv[3]), *sys.argv[4:])
