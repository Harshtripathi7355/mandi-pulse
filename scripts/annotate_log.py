"""Turn the tail of one or more log files into a single GitHub Actions annotation.

Annotations are readable through the public API without logging in, which makes them the
easiest way to see why a scheduled run failed. The API key is redacted before printing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

MAX_LINES = 25


def redact(text: str) -> str:
    key = os.environ.get("DATA_GOV_IN_API_KEY", "")
    return text.replace(key, "***") if key else text


def main(argv: list[str]) -> int:
    title, *paths = argv
    lines: list[str] = []
    for path in paths:
        p = Path(path)
        if p.exists():
            lines += [f"[{p.name}] {ln}" for ln in p.read_text(errors="replace").splitlines()]
    body = redact("\n".join(lines[-MAX_LINES:]) or "(no log output)")
    # Workflow-command escaping: %, CR and LF must be encoded.
    body = body.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::notice title={title} log tail::{body}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
