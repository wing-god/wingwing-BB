"""Git publisher for docs/ only, with mandatory pre-push security scan."""

from __future__ import annotations

import logging
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.security_scan import ALLOWED_DOCS_FILES, scan_docs

HKT = timezone(timedelta(hours=8))
logger = logging.getLogger(__name__)


class GitPublishError(RuntimeError):
    """Raised when git staging, commit, or push fails."""


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip()
        raise GitPublishError(f"git {' '.join(args)} 失敗：{msg}")
    return proc


def publish_docs(repo_root: Path) -> bool:
    """Scan docs/, stage only docs/, commit if changed, and push to origin.

    Returns True if a new commit was pushed, False if docs/ had no changes.
    """
    docs_dir = repo_root / "docs"
    logger.info("執行發佈前 docs/ 安全掃描...")
    scan_docs(docs_dir)
    logger.info("安全掃描通過。")

    _run_git(repo_root, ["add", "--", "docs"])

    staged_proc = _run_git(repo_root, ["diff", "--cached", "--name-only"])
    staged_files = [line.strip() for line in staged_proc.stdout.splitlines() if line.strip()]
    if not staged_files:
        logger.info("docs/ 無變更，略過 commit 與 push。")
        return False

    allowed_staged = {f"docs/{name}" for name in ALLOWED_DOCS_FILES}
    disallowed = [f for f in staged_files if f not in allowed_staged]
    if disallowed:
        raise GitPublishError(
            f"偵測到 docs/ 以外或未允許的暫存檔案：{', '.join(disallowed)}，已中止發佈。"
        )

    now_hkt = datetime.now(tz=HKT).strftime("%Y-%m-%d %H:%M HKT")
    commit_msg = f"chore: update HK risk table ({now_hkt})"
    _run_git(repo_root, ["commit", "-m", commit_msg])
    logger.info("已建立 commit：%s", commit_msg)

    _run_git(repo_root, ["push"])
    logger.info("已成功 push 到遠端倉庫。")
    return True
