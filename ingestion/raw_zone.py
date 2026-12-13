"""Raw (bronze) zone layout and idempotent partition writes.

Layout::

    <raw_dir>/<source>/ingest_date=YYYY-MM-DD/part-000.json.gz  (JSON lines, as-is)
    <raw_dir>/<source>/ingest_date=YYYY-MM-DD/_manifest.json

Writing a partition replaces the whole ``ingest_date=`` directory (overwrite, never append),
so running the same date twice can never produce duplicate rows.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

MANIFEST_NAME = "_manifest.json"
PART_TEMPLATE = "part-{:03d}.json.gz"


def partition_dir(raw_dir: Path, source: str, ingest_date: date) -> Path:
    return raw_dir / source / f"ingest_date={ingest_date.isoformat()}"


def records_checksum(records: Iterable[dict[str, Any]]) -> str:
    """Order-independent SHA-256 over the canonical JSON of each record."""
    lines = sorted(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in records)
    digest = hashlib.sha256()
    for line in lines:
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


_PARTITION_NAME = re.compile(r"^ingest_date=\d{4}-\d{2}-\d{2}$")


def _retry_on_lock(fn, *args, attempts: int = 20, delay: float = 0.25) -> None:
    """Run a rename/delete, retrying while Windows reports the path as in use.

    On Windows a directory cannot be renamed or removed while another process (antivirus, the
    search indexer, an editor) has a file in it open; the lock is usually released within
    a second.
    """
    for attempt in range(attempts):
        try:
            fn(*args)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def write_partition(
    raw_dir: Path,
    source: str,
    ingest_date: date,
    records: list[dict[str, Any]],
    manifest: dict[str, Any],
    *,
    rows_per_part: int = 250_000,
) -> Path:
    """Atomically replace the partition for ``ingest_date`` with ``records``."""
    target = partition_dir(raw_dir, source, ingest_date)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".tmp-{ingest_date.isoformat()}-", dir=target.parent))
    try:
        parts = []
        chunks = [records[i : i + rows_per_part] for i in range(0, len(records), rows_per_part)]
        for idx, chunk in enumerate(chunks or [[]]):
            name = PART_TEMPLATE.format(idx)
            # mtime=0 keeps the gzip bytes deterministic for identical content
            with (
                open(tmp / name, "wb") as raw_fh,
                gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz,
            ):
                for rec in chunk:
                    gz.write(json.dumps(rec, ensure_ascii=False).encode("utf-8"))
                    gz.write(b"\n")
            parts.append(name)
        full_manifest = {**manifest, "parts": parts, "rows": len(records)}
        (tmp / MANIFEST_NAME).write_text(json.dumps(full_manifest, indent=2, sort_keys=True))

        if target.exists():
            backup = target.with_name(target.name + ".old")
            if backup.exists():
                _retry_on_lock(shutil.rmtree, backup)
            _retry_on_lock(os.replace, target, backup)
            _retry_on_lock(os.replace, tmp, target)
            _retry_on_lock(shutil.rmtree, backup)
        else:
            _retry_on_lock(os.replace, tmp, target)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return target


def read_manifest(path: Path) -> dict[str, Any]:
    return json.loads((path / MANIFEST_NAME).read_text())


def read_part_file(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def read_partition(path: Path) -> list[dict[str, Any]]:
    manifest = read_manifest(path)
    out: list[dict[str, Any]] = []
    for part in manifest["parts"]:
        out.extend(read_part_file(path / part))
    return out


def list_partitions(raw_dir: Path, source: str) -> list[Path]:
    base = raw_dir / source
    if not base.exists():
        return []
    return sorted(
        p
        for p in base.glob("ingest_date=*")
        # exact names only: a leftover "ingest_date=...old" backup must never be loaded twice
        if _PARTITION_NAME.match(p.name) and p.is_dir() and (p / MANIFEST_NAME).exists()
    )
