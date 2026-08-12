#!/usr/bin/env python3
"""Phase 1A repository mapping and Phase 1B candidate pipeline."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository
from src.candidate.ranker import HIGH_RISK_THRESHOLD

TABLES = ("files", "symbols", "chunks", "signals", "candidates", "agent_runs", "findings")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BoB SAST Phase 1B candidate pipeline")
    parser.add_argument(
        "--db", default=None,
        help="SQLite database path (default: storage/sast.db)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="create the SQLite schema")
    index_parser = commands.add_parser("index", help="index C/C++ source files")
    index_parser.add_argument("--target", required=True, help="repository/directory to index")
    commands.add_parser("stats", help="show database row counts")
    scan_parser = commands.add_parser("scan", help="generate and rank candidate signals")
    scan_parser.add_argument("--target", required=True, help="previously indexed directory")
    scan_parser.add_argument(
        "--semgrep-target-mode", choices=("explicit", "repository"), default="explicit",
        help="explicit files for fixtures, or one directory target for large repositories",
    )
    candidates_parser = commands.add_parser("candidates", help="show ranked candidates")
    candidates_parser.add_argument("--min-score", type=float, default=0, help=f"minimum priority score (high-risk default is {HIGH_RISK_THRESHOLD})")
    args = parser.parse_args(argv)
    db_path = args.db

    if args.command == "init-db":
        print(f"[DB] initialized: {init_db(db_path)}")
        return 0

    init_db(db_path)
    if args.command == "index":
        with get_connection(db_path) as connection:
            ctags_result = index_repository(connection, args.target)
        print(f"[CTAGS] files={ctags_result['files']} new_symbols={ctags_result['symbols']}")
        try:
            from src.indexer.tree_sitter_chunker import chunk_repository
        except ImportError as exc:
            raise SystemExit(f"[CHUNK] missing Python dependency: {exc}") from exc
        with get_connection(db_path) as connection:
            chunk_result = chunk_repository(connection, args.target)
        print(
            f"[CHUNK] new_chunks={chunk_result['chunks']} "
            f"syntax_error_files={chunk_result['syntax_error_files']}"
        )
        return 0

    if args.command == "scan":
        from src.analyzers.ripgrep_scanner import scan as ripgrep_scan
        from src.analyzers.semgrep_scanner import availability, scan as semgrep_scan
        from src.candidate.builder import build_candidates
        from src.candidate.ranker import rank_candidates

        target = Path(args.target).expanduser().resolve()
        with get_connection(db_path) as connection:
            # Metadata is intentionally not created by scan: mapping remains an explicit Phase 1A step.
            indexed = connection.execute(
                "SELECT COUNT(*) FROM chunks JOIN files ON files.id=chunks.file_id WHERE files.path LIKE ?",
                (str(target) + "/%",),
            ).fetchone()[0]
            if not indexed:
                raise SystemExit(f"[SCAN] no chunks for target; run: python pipeline.py index --target {target}")
            rg_result = ripgrep_scan(connection, target)
            print(f"[RG] hits={rg_result['hits']} inserted={rg_result['inserted']} unmapped={rg_result['unmapped']}")
            semgrep_result = semgrep_scan(
                connection, target, target_mode=args.semgrep_target_mode
            )
            available, version = availability()
            if available:
                print(f"[SEMGREP] version={version}")
            else:
                print("[SEMGREP] WARN not installed; continuing with ripgrep signals")
            built = build_candidates(connection)
            print(f"[CANDIDATE] inserted={built['inserted']}")
            ranked = rank_candidates(connection)
            print(f"[RANK] ranked={ranked['ranked']} high_risk_threshold={HIGH_RISK_THRESHOLD}")
        return 0

    if args.command == "candidates":
        with get_connection(db_path) as connection:
            rows = connection.execute(
                """SELECT c.id, f.path, COALESCE(s.name, '<unknown>') symbol,
                          c.category, c.risk_score, ch.start_line, ch.end_line,
                          COUNT(sig.id) signal_count
                   FROM candidates c JOIN chunks ch ON ch.id=c.chunk_id
                   JOIN files f ON f.id=ch.file_id LEFT JOIN symbols s ON s.id=ch.symbol_id
                   LEFT JOIN signals sig ON sig.chunk_id=c.chunk_id AND sig.category=c.category
                   WHERE c.risk_score>=?
                   GROUP BY c.id ORDER BY c.risk_score DESC, c.id ASC""",
                (args.min_score,),
            ).fetchall()
        print("id\tfile\tsymbol\tcategory\trisk_score\tstart_line\tend_line\tsignals")
        for row in rows:
            print(f"{row['id']}\t{row['path']}\t{row['symbol']}\t{row['category']}\t{row['risk_score']:g}\t{row['start_line']}\t{row['end_line']}\t{row['signal_count']}")
        return 0

    with get_connection(db_path) as connection:
        for table in TABLES:
            count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"[STATS] {table}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
