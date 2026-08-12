"""Tree-sitter based semantic function chunker."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path
from sqlite3 import Connection

from tree_sitter import Language, Parser
import tree_sitter_c
import tree_sitter_cpp

SUPPORTED_SUFFIXES = {".c", ".cc", ".cpp", ".cxx"}
TOKEN_PATTERN = re.compile(rb"[A-Za-z_]\w*|\d+(?:\.\d+)?|[^\s\w]")


def _language_for(path: Path) -> Language:
    capsule = tree_sitter_c.language() if path.suffix.lower() == ".c" else tree_sitter_cpp.language()
    return Language(capsule)


def _function_nodes(node):
    if node.type == "function_definition":
        yield node
        return
    for child in node.children:
        yield from _function_nodes(child)


def _declarator_name(node, source: bytes) -> str | None:
    if node.type in {"identifier", "field_identifier"}:
        return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
    inner = node.child_by_field_name("declarator")
    if inner is not None:
        return _declarator_name(inner, source)
    for child in node.children:
        value = _declarator_name(child, source)
        if value:
            return value
    return None


def _symbol_id(connection: Connection, file_id: int, name: str | None, line: int):
    if name:
        row = connection.execute(
            """SELECT id FROM symbols WHERE file_id=? AND name=?
               ORDER BY ABS(start_line - ?) LIMIT 1""",
            (file_id, name, line),
        ).fetchone()
        if row:
            return int(row["id"])
    row = connection.execute(
        """SELECT id FROM symbols WHERE file_id=? AND start_line=?
           ORDER BY id LIMIT 1""",
        (file_id, line),
    ).fetchone()
    return int(row["id"]) if row else None


def chunk_repository(connection: Connection, target: str | Path) -> dict[str, int]:
    """Upsert function-definition chunks; report parse errors and continue."""
    root = Path(target).expanduser().resolve()
    created = 0
    error_files = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        resolved = path.resolve()
        file_row = connection.execute("SELECT id FROM files WHERE path=?", (str(resolved),)).fetchone()
        if not file_row:
            continue
        source = resolved.read_bytes()
        tree = Parser(_language_for(resolved)).parse(source)
        if tree.root_node.has_error:
            error_files += 1
            print(f"[CHUNK] syntax error(s), continuing: {resolved}", file=sys.stderr)
        for node in _function_nodes(tree.root_node):
            start_line = node.start_point.row + 1
            end_line = node.end_point.row + 1
            code = source[node.start_byte : node.end_byte]
            declarator = node.child_by_field_name("declarator")
            name = _declarator_name(declarator, source) if declarator else None
            symbol_id = _symbol_id(connection, int(file_row["id"]), name, start_line)
            # This lexical approximation counts identifiers, numbers and punctuation.
            # It is useful for relative sizing, not model-specific token accounting.
            token_estimate = len(TOKEN_PATTERN.findall(code))
            cursor = connection.execute(
                """INSERT OR IGNORE INTO chunks
                   (file_id, symbol_id, chunk_type, start_line, end_line,
                    code_hash, token_estimate) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (int(file_row["id"]), symbol_id, "function_definition", start_line,
                 end_line, hashlib.sha256(code).hexdigest(), token_estimate),
            )
            created += max(cursor.rowcount, 0)
    connection.commit()
    return {"chunks": created, "syntax_error_files": error_files}
