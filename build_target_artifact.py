"""Compatibility entry point for offline staging. Never activates an artifact."""
from pathlib import Path
import runpy


if __name__ == "__main__":
    builder = Path(__file__).resolve().parent / "scripts" / "spec103-stage-bundle.py"
    runpy.run_path(str(builder), run_name="__main__")
