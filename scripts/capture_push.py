"""Capture today's mandi prices and push them to the ``raw-snapshots`` branch.

data.gov.in refuses connections from outside India (GitHub-hosted runners and most foreign
cloud hosts get "connection refused"; see docs/capture_from_india.md). Run this from any
machine online in India -- a laptop via Task Scheduler/cron, or a small VM in an Indian
cloud region -- and every other step of the pipeline picks the capture up from the branch.

    python scripts/capture_push.py            # capture today (IST) and push
    python scripts/capture_push.py --no-push  # capture into data/raw only

Needs DATA_GOV_IN_API_KEY in .env (or the environment) and git credentials that can push
to the repository. Safe to run several times a day: a later run overwrites the day's
partition, and an empty API response never overwrites an existing one.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_DIR))

from ingestion.config import get_settings  # noqa: E402
from ingestion.raw_zone import list_partitions  # noqa: E402
from ingestion.snapshot import EXIT_OK  # noqa: E402
from ingestion.snapshot import main as snapshot_main  # noqa: E402

BRANCH = "raw-snapshots"


def git(*args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check)


def ensure_checkout(raw_dir: Path) -> None:
    if (raw_dir / ".git").exists():
        git("pull", "--rebase", "origin", BRANCH, cwd=raw_dir)
        return
    if raw_dir.exists() and any(raw_dir.iterdir()):
        sys.exit(f"{raw_dir} holds files but is not a {BRANCH} checkout; move it aside first")
    remote = git("remote", "get-url", "origin", cwd=REPO_DIR).stdout.strip()
    raw_dir.parent.mkdir(parents=True, exist_ok=True)
    git("clone", "--depth", "1", "--branch", BRANCH, remote, str(raw_dir))


# Never commit a partition that is still being written (temp dir) or a leftover backup.
RAW_GITIGNORE = ".tmp-*/\n*.old/\n"


def commit_and_push(raw_dir: Path, message: str) -> None:
    ignore = raw_dir / ".gitignore"
    if not ignore.exists() or ignore.read_text() != RAW_GITIGNORE:
        ignore.write_text(RAW_GITIGNORE)
    git("add", "-A", cwd=raw_dir)
    if git("diff", "--cached", "--quiet", cwd=raw_dir, check=False).returncode == 0:
        print("No change in snapshot.")
        return
    git("commit", "-m", message, cwd=raw_dir)
    for attempt in range(1, 5):
        if git("push", "origin", BRANCH, cwd=raw_dir, check=False).returncode == 0:
            print(f"pushed to {BRANCH}")
            return
        time.sleep(attempt * 10)
        git("pull", "--rebase", "origin", BRANCH, cwd=raw_dir, check=False)
    sys.exit(f"push to {BRANCH} failed after 4 attempts")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-push", action="store_true", help="capture only")
    args = parser.parse_args(argv)

    raw_dir = get_settings().raw_dir
    if not args.no_push:
        ensure_checkout(raw_dir)
    code = snapshot_main(["--raw-dir", str(raw_dir)])
    if code != EXIT_OK:
        return code
    if not args.no_push:
        days = [p.name.split("=", 1)[1] for p in list_partitions(raw_dir, "agmarknet")]
        commit_and_push(raw_dir, f"snapshot: {days[-1] if days else '?'} (local capture)")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
