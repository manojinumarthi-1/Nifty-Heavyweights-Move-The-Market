r"""
git_sync.py
Intelligent Git & GitHub Synchronization and Pending Upload Queue Manager
for `Nifty-Heavyweights-Move-The-Market`.

Key Capabilities (matching IV_charts architecture):
1. Tracks all newly generated/refreshed PDFs and index updates in `pending_git_uploads.json`.
2. Scans `git status --porcelain` so any new or modified project files are discovered automatically.
3. Strictly excludes credentials, secrets, logs, and temporary files (never uploaded to GitHub).
4. Stages files in safe batches of 50, commits, and pushes to `origin main`
   (https://github.com/manojinumarthi-1/Nifty-Heavyweights-Move-The-Market.git).
5. Mirrors the repository cleanly into `C:\Users\rupa\Desktop\Algo python\1\11\github\Nifty-Heavyweights-Move-The-Market`.
6. If push fails (e.g., network offline), preserves unuploaded files in `pending_git_uploads.json`
   so they are automatically pushed on the next daily or manual run.
"""

import os
import json
import shutil
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

PROJECT_DIR = Path(__file__).resolve().parent
PENDING_UPLOADS_JSON = PROJECT_DIR / "pending_git_uploads.json"

GITHUB_USER = os.environ.get("GITHUB_USER", "manojinumarthi-1")
GITHUB_EMAIL = os.environ.get("GITHUB_EMAIL", "manojinumarthi5@gmail.com")
GITHUB_REPO_NAME = "Nifty-Heavyweights-Move-The-Market"
GITHUB_REMOTE_URL = f"https://github.com/{GITHUB_USER}/{GITHUB_REPO_NAME}.git"
GITHUB_MIRROR_DIR = Path(r"C:\Users\rupa\Desktop\Algo python\1\11\github") / GITHUB_REPO_NAME

LOG_PREFIX = "[GIT_SYNC]"

EXCLUDED_BASENAMES = {
    PENDING_UPLOADS_JSON.name,
    "credentials.json",
    ".env",
    "Workbook1.xlsx",
    "Thumbs.db",
    ".DS_Store",
}
EXCLUDED_DIRS = {".git", "__pycache__", ".pytest_cache", "logs", ".venv", "venv", ".chrome_gocharting_profile", "fut_charts"}


def _get_logger() -> logging.Logger:
    logger = logging.getLogger("daily_pdf_updater")
    if not logger.handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    return logger


def _run_git(args: List[str], cwd: Path = PROJECT_DIR) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def ensure_git_repo_initialized() -> bool:
    logger = _get_logger()
    git_dir = PROJECT_DIR / ".git"
    try:
        if not git_dir.exists():
            logger.info(f"{LOG_PREFIX} Initializing Git repository in {PROJECT_DIR}...")
            _run_git(["init", "-b", "main"])

        _run_git(["config", "user.name", GITHUB_USER])
        _run_git(["config", "user.email", GITHUB_EMAIL])

        branch_res = _run_git(["symbolic-ref", "--short", "HEAD"])
        if branch_res.returncode != 0 or branch_res.stdout.strip() != "main":
            _run_git(["branch", "-M", "main"])

        rem_res = _run_git(["remote", "get-url", "origin"])
        if rem_res.returncode != 0:
            _run_git(["remote", "add", "origin", GITHUB_REMOTE_URL])
            logger.info(f"{LOG_PREFIX} Configured remote origin -> {GITHUB_REMOTE_URL}")
        elif rem_res.stdout.strip() != GITHUB_REMOTE_URL:
            _run_git(["remote", "set-url", "origin", GITHUB_REMOTE_URL])

        return True
    except Exception as e:
        logger.error(f"{LOG_PREFIX} Error initializing Git repository: {e}")
        return False


def load_pending_queue() -> Dict[str, Any]:
    if not PENDING_UPLOADS_JSON.exists():
        return {"last_updated": None, "last_pushed_at": None, "pending_files": []}
    try:
        with open(PENDING_UPLOADS_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
            if "pending_files" not in data or not isinstance(data["pending_files"], list):
                data["pending_files"] = []
            return data
    except Exception:
        return {"last_updated": None, "last_pushed_at": None, "pending_files": []}


def save_pending_queue(data: Dict[str, Any]) -> None:
    data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(PENDING_UPLOADS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def _is_excluded(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(p in EXCLUDED_DIRS for p in parts):
        return True
    base = parts[-1]
    if base in EXCLUDED_BASENAMES:
        return True
    if base.endswith((".secret", ".key", ".pem", ".log", ".pyc")):
        return True
    return False


def _to_rel_posix(path_item: Any) -> Optional[str]:
    try:
        p = Path(path_item).resolve()
        rel = p.relative_to(PROJECT_DIR.resolve())
        return rel.as_posix()
    except Exception:
        s = str(path_item).replace("\\", "/").strip()
        return s if s else None


def enqueue_files_for_upload(file_paths: List[Any]) -> List[str]:
    ensure_git_repo_initialized()
    queue_data = load_pending_queue()
    pending_set = set(queue_data.get("pending_files", []))

    for fp in file_paths:
        if not fp:
            continue
        rel = _to_rel_posix(fp)
        if rel and not _is_excluded(rel) and (PROJECT_DIR / rel).exists():
            pending_set.add(rel)

    status_res = _run_git(["status", "--porcelain", "-uall"])
    if status_res.returncode == 0:
        for line in status_res.stdout.splitlines():
            if len(line) > 3:
                raw_path = line[3:].strip().strip('"')
                if " -> " in raw_path:
                    raw_path = raw_path.split(" -> ")[-1].strip().strip('"')
                rel = raw_path.replace("\\", "/")
                if rel and not _is_excluded(rel) and (PROJECT_DIR / rel).exists():
                    pending_set.add(rel)

    cleaned_list = sorted([
        f for f in pending_set
        if (PROJECT_DIR / f).exists() and not _is_excluded(f)
    ])
    queue_data["pending_files"] = cleaned_list
    save_pending_queue(queue_data)
    return cleaned_list


def _sync_local_github_mirror() -> None:
    logger = _get_logger()
    try:
        if (GITHUB_MIRROR_DIR / ".git").exists():
            pull_res = _run_git(["pull", "origin", "main"], cwd=GITHUB_MIRROR_DIR)
            if pull_res.returncode == 0:
                logger.info(f"{LOG_PREFIX} Pulled latest main into mirror: {GITHUB_MIRROR_DIR}")
                return
        os.makedirs(GITHUB_MIRROR_DIR, exist_ok=True)
        for item in os.listdir(PROJECT_DIR):
            if item in EXCLUDED_DIRS or item in EXCLUDED_BASENAMES:
                continue
            src = PROJECT_DIR / item
            dst = GITHUB_MIRROR_DIR / item
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
        logger.info(f"{LOG_PREFIX} Updated local GitHub mirror directory: {GITHUB_MIRROR_DIR}")
    except Exception as e:
        logger.warning(f"{LOG_PREFIX} Could not update local mirror directory {GITHUB_MIRROR_DIR}: {e}")


def sync_pending_to_github(
    new_files: Optional[List[Any]] = None,
    commit_message: Optional[str] = None,
    push_remote: bool = True,
) -> Dict[str, Any]:
    logger = _get_logger()
    for h in logger.handlers:
        try:
            h.flush()
        except Exception:
            pass

    pending_files = enqueue_files_for_upload(new_files or [])
    if not push_remote:
        _sync_local_github_mirror()
        return {
            "pushed": False,
            "synced_count": 0,
            "queued_count": len(pending_files),
            "pending_files": pending_files,
            "message": "Queued locally (push_remote=False)",
        }

    if not pending_files:
        ahead_check = _run_git(["rev-list", "origin/main..HEAD", "--count"])
        has_unpushed = ahead_check.returncode == 0 and int(ahead_check.stdout.strip() or "0") > 0
        if not has_unpushed:
            logger.info(f"{LOG_PREFIX} Already in sync with GitHub.")
            _sync_local_github_mirror()
            return {
                "pushed": True,
                "synced_count": 0,
                "queued_count": 0,
                "pending_files": [],
                "message": "Already in sync with GitHub.",
            }

    # Stage in batches of 50 to avoid Windows command-line length limits
    batch_size = 50
    for i in range(0, len(pending_files), batch_size):
        chunk = pending_files[i : i + batch_size]
        _run_git(["add", "--"] + chunk)

    queue_data = load_pending_queue()
    last_pushed_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    queue_data["pending_files"] = []
    queue_data["last_pushed_at"] = last_pushed_ts
    save_pending_queue(queue_data)
    _run_git(["add", PENDING_UPLOADS_JSON.name])

    if not commit_message:
        commit_message = f"Auto-sync Nifty Heavyweights OI Reports ({len(pending_files)} files) - {last_pushed_ts}"

    commit_res = _run_git(["commit", "-m", commit_message])
    if commit_res.returncode == 0:
        logger.info(f"{LOG_PREFIX} Created commit: {commit_message}")

    push_res = _run_git(["push", "-u", "origin", "main"])
    if push_res.returncode == 0:
        logger.info(f"{LOG_PREFIX} Successfully pushed {len(pending_files)} file(s) to {GITHUB_REMOTE_URL}")
        _sync_local_github_mirror()
        return {
            "pushed": True,
            "synced_count": len(pending_files),
            "queued_count": 0,
            "pending_files": [],
            "message": "Successfully pushed to GitHub.",
        }
    else:
        err_out = (push_res.stderr or push_res.stdout or "Unknown git push error").strip()
        logger.warning(f"{LOG_PREFIX} Git push failed ({err_out}). Preserving {len(pending_files)} file(s) in queue.")
        queue_data["pending_files"] = pending_files
        save_pending_queue(queue_data)
        return {
            "pushed": False,
            "synced_count": 0,
            "queued_count": len(pending_files),
            "pending_files": pending_files,
            "message": err_out,
        }


if __name__ == "__main__":
    res = sync_pending_to_github(commit_message=None, push_remote=True)
    print(json.dumps(res, indent=2))
