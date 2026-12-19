# SPEC164 Stable launcher RECORD paths

The native protection artifact's site-packages directory is rooted below its
artifact digest. Pip-generated console scripts embed their interpreter path,
which makes an installation at that digest path self-referential when the
interpreter also lives below it.

`scripts/spec164-stable-launchers.py` supports a versioned, root-owned launcher
runtime outside the digest directory. Install the exact locked wheels into
that runtime first. Keep it immutable for its full lifetime and derive its
path from the Python ABI, project wheel and locked dependency inputs. New
inputs receive a new runtime path under `launcher-runtimes/`. Copy the installed
site-packages tree into a candidate at the
final digest-root depth, then run the helper with that site's path and the launcher's
`bin` directory. The helper rewrites only launcher path fields in installed
RECORD files. It verifies launcher bytes against each existing RECORD hash and
size, and leaves those byte pins unchanged. The relative path remains stable
when the candidate's digest directory name changes, provided the two roots
share the same installation parent.
The helper requires the `artifacts/<digest>/runtime/lib/pythonX.Y/site-packages`
and sibling `launcher-runtimes/<digest>/bin` layouts and rejects paths outside
that shared parent before rewriting any RECORD file.

Build the artifact digest only after this rewrite. Copy the package tree into
the digest selected by that digest and validate the resulting manifest with the
fork's original `validate_manifest` and the WAG production module-root gate.
Run the cross-UID checks against the same candidate. Do not run the SearXNG
launcher as part of this offline validation.

The helper does not install packages, construct the manifest, approve an
artifact, or authorize deployment. Its offline regression tests run through
the repository's regular `scripts/*.test.py` CI sweep.
