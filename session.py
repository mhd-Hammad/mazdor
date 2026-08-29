"""
Mazdor session logging — JSONL files in .mazdor/sessions/.
Full record of every turn, never compacted. The "black box recorder."
"""

import json
import uuid
from pathlib import Path
from datetime import datetime, timezone


def create_session(sessions_dir: Path) -> tuple[str, Path]:
    """Create a new session: returns (session_id, session_file_path)."""
    sessions_dir.mkdir(parents=True, exist_ok=True)
    session_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
    session_file = sessions_dir / f"{session_id}.jsonl"
    meta = {
        "type": "session",
        "session_id": session_id,
        "cwd": str(Path(".").resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    with session_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(meta) + "\n")
    return session_id, session_file


def log_messages(session_file: Path, messages) -> None:
    """Append new messages from a turn to the session log."""
    if messages:
        entry = {"type": "messages", "messages": [str(m) for m in messages]}
        with session_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def log_error(session_file: Path, error: str, prompt: str, history_len: int) -> None:
    """Log a failed turn before history is cleared."""
    fail_entry = {
        "type": "error",
        "error": error,
        "prompt": prompt,
        "history_len": history_len,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    with session_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(fail_entry) + "\n")