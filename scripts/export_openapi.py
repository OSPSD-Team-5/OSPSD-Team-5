"""Export the FastAPI OpenAPI schema deterministically for web client generation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402

DEFAULT_OUTPUT = ROOT / "web" / "openapi.json"


def render_openapi() -> str:
    """Return a stable, pretty-printed OpenAPI JSON document."""
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Destination path for the OpenAPI JSON file.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if the existing OpenAPI file differs from the app schema.",
    )
    args = parser.parse_args(argv)

    rendered = render_openapi()
    if args.check:
        if not args.output.exists():
            print(f"Missing OpenAPI snapshot: {args.output}", file=sys.stderr)
            return 1
        existing = args.output.read_text(encoding="utf-8")
        if existing != rendered:
            print(
                f"OpenAPI snapshot drifted: {args.output}. "
                "Run `uv run python scripts/export_openapi.py` and regenerate `web/`.",
                file=sys.stderr,
            )
            return 1
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
