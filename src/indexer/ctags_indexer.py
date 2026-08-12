"""Universal Ctags JSON indexer for C and C++ repositories."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from sqlite3 import Connection

SUPPORTED_SUFFIXES = {".c": "C", ".cc": "C++", ".cpp": "C++", ".cxx": "C++"}


def ensure_ctags_json() -> None:
    """Raise a useful error unless Universal Ctags has JSON output support."""
    try:
        result = subprocess.run(
            ["ctags", "--list-features"], capture_output=True, text=True, check=True
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Universal Ctags is required") from exc
    if "json" not in result.stdout.split():
        raise RuntimeError("Installed ctags does not support JSON output")


def _upsert_file(connection: Connection, path: Path) -> int:
    data = path.read_bytes()
    language = SUPPORTED_SUFFIXES[path.suffix.lower()]
    connection.execute(
        """INSERT INTO files(path, language, size_bytes, sha256)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(path) DO UPDATE SET
             language=excluded.language, size_bytes=excluded.size_bytes,
             sha256=excluded.sha256""",
        (str(path), language, len(data), hashlib.sha256(data).hexdigest()),
    )
    row = connection.execute("SELECT id FROM files WHERE path = ?", (str(path),)).fetchone()
    return int(row["id"])


def index_repository(connection: Connection, target: str | Path) -> dict[str, int]:
    """Run Ctags without a tag file and upsert file/symbol metadata."""
    ensure_ctags_json()
    root = Path(target).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Index target is not a directory: {root}")

    source_files = sorted(
        path.resolve()
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )
    file_ids = {path: _upsert_file(connection, path) for path in source_files}
    if not source_files:
        connection.commit()
        return {"files": 0, "symbols": 0}

    command = [
        "ctags", "--output-format=json", "--fields=+neKSt", "--extras=+f",
        "--languages=C,C++", "-f", "-", *[str(path) for path in source_files],
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ctags failed: {result.stderr.strip()}")

    inserted = 0
    for line in result.stdout.splitlines():
        try:
            tag = json.loads(line)
        except json.JSONDecodeError:
            continue
        if tag.get("_type") != "tag" or not tag.get("path") or not tag.get("name"):
            continue
        if tag.get("kind") == "file":
            continue
        file_path = Path(tag["path"]).expanduser().resolve()
        file_id = file_ids.get(file_path)
        if file_id is None:
            continue
        start = int(tag.get("line") or 1)
        end = int(tag.get("end") or start)
        scope = tag.get("scope")
        cursor = connection.execute(
            """INSERT OR IGNORE INTO symbols
               (file_id, name, kind, scope, start_line, end_line)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (file_id, tag["name"], tag.get("kind", "unknown"), scope, start, end),
        )
        inserted += max(cursor.rowcount, 0)
    connection.commit()
    return {"files": len(source_files), "symbols": inserted}
