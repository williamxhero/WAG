# SPEC60 bounded live smoke receipt, 2026-12-30

This receipt records one bounded run on `yosef-server` using the existing
`evidence-live-smoke.mjs` launcher. It issued five fixed Chinese searches and
stopped after ten successful `web_read` calls.

The run completed all five searches with 15 results each and completed ten
reads. Three reads had publisher timestamps, but none fell inside the selected
2026-12-29 onward evidence window. Nine candidate reads failed before ten
successes. This is current live functionality evidence and does not satisfy
the strict date-quality gate or public readiness gate.

Receipt SHA-256 is `a2470430f50e0648face6e81bbc1ea6556d14d555b64d2f9f9dca087224da876`.
