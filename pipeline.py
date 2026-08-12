#!/usr/bin/env python3
"""Phase 1A command-line pipeline."""

from __future__ import annotations

import argparse

from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository

TABLES = ("files", "symbols", "chunks", "signals", "candidates", "agent_runs", "findings")


def main() -> int:
    parser = argparse.ArgumentParser(description="BoB SAST Phase 1A repository mapper")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="create the SQLite schema")
    index_parser = commands.add_parser("index", help="index C/C++ source files")
    index_parser.add_argument("--target", required=True, help="repository/directory to index")
    commands.add_parser("stats", help="show database row counts")
    args = parser.parse_args()

    if args.command == "init-db":
        print(f"[DB] initialized: {init_db()}")
        return 0

    init_db()
    if args.command == "index":
        with get_connection() as connection:
            ctags_result = index_repository(connection, args.target)
        print(f"[CTAGS] files={ctags_result['files']} new_symbols={ctags_result['symbols']}")
        try:
            from src.indexer.tree_sitter_chunker import chunk_repository
        except ImportError as exc:
            raise SystemExit(f"[CHUNK] missing Python dependency: {exc}") from exc
        with get_connection() as connection:
            chunk_result = chunk_repository(connection, args.target)
        print(
            f"[CHUNK] new_chunks={chunk_result['chunks']} "
            f"syntax_error_files={chunk_result['syntax_error_files']}"
        )
        return 0

    with get_connection() as connection:
        for table in TABLES:
            count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"[STATS] {table}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
