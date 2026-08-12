"""Generate candidate signals from ripgrep JSON output."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import Connection

from src.source_files import C_CPP_SUFFIXES


@dataclass(frozen=True)
class Rule:
    rule_id: str
    pattern: str
    category: str
    severity: str
    message: str


RULES = (
    Rule("rg-strcpy", r"\bstrcpy\s*\(", "memory", "high", "strcpy call"),
    Rule("rg-strcat", r"\bstrcat\s*\(", "memory", "high", "strcat call"),
    Rule("rg-sprintf", r"\bsprintf\s*\(", "memory", "high", "sprintf call"),
    Rule("rg-vsprintf", r"\bvsprintf\s*\(", "memory", "high", "vsprintf call"),
    Rule("rg-memcpy", r"\bmemcpy\s*\(", "memory", "medium", "memcpy call"),
    Rule("rg-memmove", r"\bmemmove\s*\(", "memory", "medium", "memmove call"),
    Rule("rg-system", r"\bsystem\s*\(", "dataflow", "high", "system command sink"),
    Rule("rg-popen", r"\bpopen\s*\(", "dataflow", "high", "popen command sink"),
    Rule("rg-exec", r"\b(?:execl|execlp|execv|execvp|execve)\s*\(", "dataflow", "high", "exec-family sink"),
    Rule("rg-atoi-atol", r"\b(?:atoi|atol)\s*\(", "integer_logic", "low", "unchecked integer conversion"),
    Rule("rg-allocation-arithmetic", r"\b(?:malloc|calloc|realloc)\s*\([^;\n]*(?:\*|\+)[^;\n]*\)", "integer_logic", "low", "allocation size arithmetic"),
)


def _chunk_for_line(connection: Connection, file_id: int, line: int) -> int | None:
    row = connection.execute(
        """SELECT id FROM chunks WHERE file_id=? AND start_line<=? AND end_line>=?
           ORDER BY (end_line-start_line) ASC, id ASC LIMIT 1""",
        (file_id, line, line),
    ).fetchone()
    return int(row["id"]) if row else None


def scan(connection: Connection, target: str | Path) -> dict[str, int]:
    """Scan *target* and insert idempotent, chunk-linked ripgrep signals."""
    root = Path(target).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Scan target is not a directory: {root}")
    inserted = hits = unmapped = 0
    source_glob = "*.{" + ",".join(suffix.removeprefix(".") for suffix in C_CPP_SUFFIXES) + "}"
    for rule in RULES:
        result = subprocess.run(
            ["rg", "--json", "--line-number", "--glob", source_glob, rule.pattern, str(root)],
            capture_output=True, text=True, check=False,
        )
        if result.returncode not in (0, 1):
            raise RuntimeError(f"ripgrep failed for {rule.rule_id}: {result.stderr.strip()}")
        for raw in result.stdout.splitlines():
            event = json.loads(raw)
            if event.get("type") != "match":
                continue
            data = event["data"]
            path = Path(data["path"]["text"]).expanduser().resolve()
            line = int(data["line_number"])
            file_row = connection.execute("SELECT id FROM files WHERE path=?", (str(path),)).fetchone()
            if not file_row:
                unmapped += 1
                continue
            file_id = int(file_row["id"])
            chunk_id = _chunk_for_line(connection, file_id, line)
            if chunk_id is None:
                unmapped += 1
                continue
            hits += 1
            cursor = connection.execute(
                """INSERT OR IGNORE INTO signals
                   (chunk_id,file_id,tool,rule_id,category,line,severity,message)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (chunk_id, file_id, "ripgrep", rule.rule_id, rule.category, line, rule.severity, rule.message),
            )
            inserted += max(cursor.rowcount, 0)
    connection.commit()
    return {"hits": hits, "inserted": inserted, "unmapped": unmapped}
