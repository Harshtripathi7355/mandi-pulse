"""capture_push: clone raw-snapshots, capture, commit and push (git remote is a local bare repo)."""

from __future__ import annotations

import importlib.util
import subprocess
from datetime import date
from pathlib import Path

import pytest

from ingestion.raw_zone import write_partition

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "capture_push.py"


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture()
def module():
    spec = importlib.util.spec_from_file_location("capture_push", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    _git("init", "--bare", "-b", "main", str(bare))
    seed = tmp_path / "seed"
    _git("init", "-b", "raw-snapshots", str(seed))
    (seed / "README.md").write_text("# raw-snapshots\n")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "add", ".", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init", cwd=seed)
    _git("push", str(bare), "raw-snapshots", cwd=seed)
    return bare


def test_capture_commits_and_pushes(module, remote, tmp_path, monkeypatch):
    raw_dir = tmp_path / "data" / "raw"
    monkeypatch.setattr(module, "get_settings", lambda: type("S", (), {"raw_dir": raw_dir})())
    real_git = module.git

    def fake_git(*args, cwd=None, check=True):
        if args[:3] == ("remote", "get-url", "origin"):
            return subprocess.CompletedProcess(args, 0, stdout=str(remote), stderr="")
        return real_git(*args, cwd=cwd, check=check)

    monkeypatch.setattr(module, "git", fake_git)

    def fake_snapshot(argv):
        assert argv == ["--raw-dir", str(raw_dir)]
        rec = [{"state": "Haryana", "market": "Sirsa", "modal_price": "2400"}]
        write_partition(raw_dir, "agmarknet", date(2026, 12, 14), rec, {"status": "success"})
        return module.EXIT_OK

    monkeypatch.setattr(module, "snapshot_main", fake_snapshot)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    assert module.main([]) == module.EXIT_OK
    log = _git("--git-dir", str(remote), "log", "--format=%s", "raw-snapshots")
    assert log.splitlines()[0] == "snapshot: 2026-12-14 (local capture)"
    files = _git("--git-dir", str(remote), "ls-tree", "-r", "--name-only", "raw-snapshots")
    assert "agmarknet/ingest_date=2026-12-14/part-000.json.gz" in files

    # A second run with no new data makes no commit.
    assert module.main([]) == module.EXIT_OK
    log = _git("--git-dir", str(remote), "log", "--format=%s", "raw-snapshots")
    assert len(log.splitlines()) == 2


def test_failed_capture_pushes_nothing(module, remote, tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    monkeypatch.setattr(module, "get_settings", lambda: type("S", (), {"raw_dir": raw_dir})())
    monkeypatch.setattr(module, "snapshot_main", lambda argv: 2)
    assert module.main(["--no-push"]) == 2
