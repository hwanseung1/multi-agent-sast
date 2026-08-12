"""Build a minimal, hash-validated context for one function chunk."""

from __future__ import annotations

import hashlib
from pathlib import Path
from sqlite3 import Connection
from typing import Any, Iterable


class ContextBuildError(ValueError):
    """Raised when indexed source cannot safely form an agent context."""


class StaleSourceError(ContextBuildError):
    """Raised when source no longer matches its indexing-time hash."""


def _safe_source_path(file_path: str, target_root: str | Path) -> Path:
    root = Path(target_root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ContextBuildError(f"target root is not a directory: {root}")
    path = Path(file_path).expanduser().resolve(strict=True)
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ContextBuildError(f"source path is outside target root: {path}") from exc
    if not path.is_file():
        raise ContextBuildError(f"source path is not a file: {path}")
    return path


def _read_inclusive_lines(path: Path, start_line: int, end_line: int) -> bytes:
    """Read a 1-based inclusive range in the same form hashed by the chunker.

    Tree-sitter's function node ends immediately after the closing token, before
    the line terminator. Function nodes in this index begin at the first byte of
    their start line, so only the final line terminator is excluded.
    """
    lines = path.read_bytes().splitlines(keepends=True)
    if start_line < 1 or end_line < start_line or end_line > len(lines):
        raise ContextBuildError(
            f"invalid source line range {start_line}-{end_line} for {path} "
            f"({len(lines)} lines)"
        )
    source = b"".join(lines[start_line - 1 : end_line])
    if source.endswith(b"\n"):
        source = source[:-1]
        if source.endswith(b"\r"):
            source = source[:-1]
    return source


def build_context(
    connection: Connection,
    target_root: str | Path,
    chunk_id: int,
    candidate_ids: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Return one source-bearing context packet for a unique chunk."""
    row = connection.execute(
        """SELECT ch.id chunk_id, f.path file,
                  COALESCE(s.name, '<unknown>') symbol,
                  ch.start_line, ch.end_line, ch.code_hash, ch.token_estimate
           FROM chunks ch JOIN files f ON f.id=ch.file_id
           LEFT JOIN symbols s ON s.id=ch.symbol_id WHERE ch.id=?""",
        (chunk_id,),
    ).fetchone()
    if row is None:
        raise ContextBuildError(f"chunk not found: {chunk_id}")

    parameters: list[Any] = [chunk_id]
    candidate_filter = ""
    selected = sorted(set(int(value) for value in candidate_ids)) if candidate_ids is not None else None
    if selected is not None:
        if not selected:
            raise ContextBuildError(f"no candidates selected for chunk: {chunk_id}")
        candidate_filter = f" AND id IN ({','.join('?' for _ in selected)})"
        parameters.extend(selected)
    candidates = connection.execute(
        f"""SELECT id, category, risk_score FROM candidates
             WHERE chunk_id=?{candidate_filter} ORDER BY id""",
        parameters,
    ).fetchall()
    if not candidates:
        raise ContextBuildError(f"candidates not found for chunk: {chunk_id}")

    signals = connection.execute(
        """SELECT tool, rule_id, category, line, severity, message
           FROM signals WHERE chunk_id=? ORDER BY line, id""",
        (chunk_id,),
    ).fetchall()
    path = _safe_source_path(row["file"], target_root)
    source_bytes = _read_inclusive_lines(path, int(row["start_line"]), int(row["end_line"]))
    actual_hash = hashlib.sha256(source_bytes).hexdigest()
    stale = actual_hash != row["code_hash"]
    if stale:
        raise StaleSourceError(
            f"source changed after indexing; re-index required (chunk {chunk_id})"
        )

    categories: list[str] = []
    for candidate in candidates:
        if candidate["category"] not in categories:
            categories.append(candidate["category"])
    return {
        "chunk_id": int(row["chunk_id"]),
        "file": row["file"],
        "symbol": row["symbol"],
        "start_line": int(row["start_line"]),
        "end_line": int(row["end_line"]),
        "candidate_ids": [int(value["id"]) for value in candidates],
        "categories": categories,
        "max_risk_score": max(float(value["risk_score"]) for value in candidates),
        "source_token_estimate": int(row["token_estimate"]),
        "code_hash": row["code_hash"],
        "stale": False,
        "signals": [dict(value) for value in signals],
        "source": source_bytes.decode("utf-8", errors="replace"),
    }


def context_metadata(context: dict[str, Any]) -> dict[str, Any]:
    """Return a source-free copy suitable for a persisted execution plan."""
    return {key: value for key, value in context.items() if key != "source"}
