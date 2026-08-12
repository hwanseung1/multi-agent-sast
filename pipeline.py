#!/usr/bin/env python3
"""Phase 1A repository mapping and Phase 1B candidate pipeline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3

from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository
from src.candidate.ranker import HIGH_RISK_THRESHOLD

TABLES = ("files", "symbols", "chunks", "signals", "candidates", "agent_runs", "findings")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SAST candidate and specialist agent pipeline")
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
    metrics_parser = commands.add_parser("metrics", help="show repository/token reduction metrics")
    metrics_parser.add_argument("--min-score", type=float, default=HIGH_RISK_THRESHOLD, help=f"high-risk minimum score (default: {HIGH_RISK_THRESHOLD})")
    metrics_parser.add_argument("--json", type=Path, metavar="PATH", help="write the same metrics to a JSON file")
    batches_parser = commands.add_parser("batches", help="plan three token-balanced high-risk batches")
    batches_parser.add_argument("--min-score", type=float, default=HIGH_RISK_THRESHOLD, help=f"high-risk minimum score (default: {HIGH_RISK_THRESHOLD})")
    batches_parser.add_argument("--json", type=Path, metavar="PATH", help="write the batch plan to a JSON file")
    context_parser = commands.add_parser("context", help="build one hash-validated function context")
    context_parser.add_argument("--target-root", required=True, type=Path, help="allowed source repository root")
    context_parser.add_argument("--chunk-id", required=True, type=int, help="function chunk ID")
    context_parser.add_argument("--show-source", action="store_true", help="print the function source")
    agent_plan_parser = commands.add_parser("agent-plan", help="build a deterministic agent execution plan")
    agent_plan_parser.add_argument("--target-root", required=True, type=Path, help="allowed source repository root")
    agent_plan_parser.add_argument("--min-score", type=float, default=HIGH_RISK_THRESHOLD, help=f"high-risk minimum score (default: {HIGH_RISK_THRESHOLD})")
    agent_plan_parser.add_argument("--json", type=Path, metavar="PATH", help="write the source-free plan to JSON")
    agent_run_parser = commands.add_parser("agent-run", help="run specialist agents with a selected backend")
    agent_run_parser.add_argument("--target-root", required=True, type=Path, help="allowed source repository root")
    agent_run_parser.add_argument("--min-score", type=float, default=HIGH_RISK_THRESHOLD, help=f"high-risk minimum score (default: {HIGH_RISK_THRESHOLD})")
    agent_run_parser.add_argument("--backend", choices=("mock",), default="mock", help="LLM backend (currently mock only)")
    agent_run_parser.add_argument("--batch", type=int, choices=(1, 2, 3), help="run one batch instead of all three")
    agent_run_parser.add_argument("--json", type=Path, metavar="PATH", help="write source-free results to JSON")
    args = parser.parse_args(argv)
    db_path = args.db

    if args.command == "init-db":
        print(f"[DB] initialized: {init_db(db_path)}")
        return 0

    if args.command == "metrics":
        from src.metrics import collect_repository_metrics

        path = Path(db_path).expanduser().resolve() if db_path else Path("storage/sast.db").resolve()
        if not path.is_file():
            raise SystemExit(f"[METRICS] database not found: {path}")
        # URI read-only mode prevents metrics from creating or changing DB rows.
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as connection:
            connection.row_factory = sqlite3.Row
            metrics = collect_repository_metrics(connection, args.min_score)
        _print_metrics(metrics)
        if args.json:
            output_path = args.json.expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"\n[METRICS] JSON: {output_path}")
        return 0

    if args.command == "batches":
        from src.batching import build_batch_plan

        path = Path(db_path).expanduser().resolve() if db_path else Path("storage/sast.db").resolve()
        if not path.is_file():
            raise SystemExit(f"[BATCH] database not found: {path}")
        # Read-only URI mode makes planning safe for existing analysis databases.
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as connection:
            connection.row_factory = sqlite3.Row
            plan = build_batch_plan(connection, args.min_score)
        _print_batches(plan)
        if args.json:
            output_path = args.json.expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"\n[BATCH] JSON: {output_path}")
        return 0

    if args.command == "context":
        from src.context import ContextBuildError, build_context

        path = _existing_database(db_path, "CONTEXT")
        try:
            with _readonly_connection(path) as connection:
                context = build_context(connection, args.target_root, args.chunk_id)
        except (ContextBuildError, OSError) as exc:
            raise SystemExit(f"[CONTEXT] ERROR: {exc}") from exc
        _print_context(context, args.show_source)
        return 0

    if args.command == "agent-plan":
        from src.context import ContextBuildError
        from src.routing import build_agent_plan

        path = _existing_database(db_path, "AGENT PLAN")
        try:
            with _readonly_connection(path) as connection:
                plan = build_agent_plan(connection, args.target_root, args.min_score)
        except (ContextBuildError, OSError) as exc:
            raise SystemExit(f"[AGENT PLAN] ERROR: {exc}") from exc
        _print_agent_plan(plan)
        if args.json:
            output_path = args.json.expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"\n[AGENT PLAN] JSON: {output_path}")
        return 0

    if args.command == "agent-run":
        from src.agents import run_agent_plan
        from src.backends import MockBackend
        from src.context import ContextBuildError

        path = _existing_database(db_path, "AGENT")
        try:
            with get_connection(path) as connection:
                report = run_agent_plan(
                    connection, args.target_root, MockBackend(), args.min_score, args.batch
                )
        except (ContextBuildError, OSError, ValueError) as exc:
            raise SystemExit(f"[AGENT] ERROR: {exc}") from exc
        _print_agent_run(report)
        if args.json:
            output_path = args.json.expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"\n[AGENT] JSON: {output_path}")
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


def _print_metrics(metrics: dict) -> None:
    repository = metrics["repository"]
    static = metrics["static_analysis"]
    categories = metrics["candidate_category"]
    reduction = metrics["reduction"]
    total_tokens = metrics["token_estimate"]["total_chunk_estimated_tokens"]

    print("[METRICS] Repository")
    print(f"files: {repository['files']}")
    print(f"symbols: {repository['symbols']}")
    print(f"function_chunks: {repository['function_chunks']}")
    print("\n[METRICS] Static Filtering")
    print(f"signals: {static['signals']}")
    print(f"candidates: {static['candidates']}")
    print(f"unique_candidate_chunks: {static['unique_candidate_chunks']}")
    print(f"high_risk_candidates: {static['high_risk_candidates']}")
    print(f"unique_high_risk_chunks: {static['unique_high_risk_chunks']}")
    print(f"high_risk_min_score: {metrics['min_score']:g}")
    print("\n[METRICS] Candidate Category")
    for category, values in categories.items():
        print(
            f"{category}: candidate_count={values['candidate_count']} "
            f"high_risk_count={values['high_risk_count']}"
        )
    print("\n[METRICS] Estimated Tokens")
    print(f"all_chunks: {total_tokens}")
    print(f"candidate_chunks: {reduction['candidate_token_estimate']}")
    print(f"high_risk_chunks: {reduction['high_risk_token_estimate']}")
    print("\n[METRICS] Reduction")
    print(f"candidate_chunk_reduction: {reduction['candidate_chunk_reduction_ratio']:.2%}")
    print(f"high_risk_chunk_reduction: {reduction['high_risk_chunk_reduction_ratio']:.2%}")
    print(f"candidate_estimated_token_reduction: {reduction['candidate_token_reduction_ratio']:.2%}")
    print(f"high_risk_estimated_token_reduction: {reduction['high_risk_token_reduction_ratio']:.2%}")


def _print_batches(plan: dict) -> None:
    summary = plan["summary"]
    print("[BATCH] Input")
    print(f"high_risk_candidates: {summary['total_high_risk_candidates']}")
    print(f"unique_chunks: {summary['total_unique_high_risk_chunks']}")
    print(f"estimated_tokens: {summary['total_estimated_tokens']}")
    for batch in plan["batches"]:
        print(f"\n[BATCH {batch['batch_id']}]")
        print(f"chunks: {batch['unique_chunks']}")
        print(f"candidates: {batch['candidate_count']}")
        print(f"estimated_tokens: {batch['estimated_tokens']}")
        for category, count in batch["category_counts"].items():
            print(f"{category}: {count}")
        print(f"max_risk_score: {batch['max_risk_score']:g}")
        print(f"average_risk_score: {batch['average_risk_score']:.2f}")
    print("\n[BATCH] Balance")
    print(f"min_tokens: {summary['min_batch_tokens']}")
    print(f"max_tokens: {summary['max_batch_tokens']}")
    print(f"spread: {summary['token_spread']}")
    print(f"imbalance_ratio: {summary['token_imbalance_ratio']:.4f}")


def _existing_database(db_path: str | None, label: str) -> Path:
    path = Path(db_path).expanduser().resolve() if db_path else Path("storage/sast.db").resolve()
    if not path.is_file():
        raise SystemExit(f"[{label}] database not found: {path}")
    return path


def _readonly_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _print_context(context: dict, show_source: bool) -> None:
    print("[CONTEXT]")
    print(f"chunk_id: {context['chunk_id']}")
    print(f"file: {context['file']}")
    print(f"symbol: {context['symbol']}")
    print(f"line_range: {context['start_line']}-{context['end_line']}")
    print(f"candidate_ids: {', '.join(map(str, context['candidate_ids']))}")
    print(f"categories: {', '.join(context['categories'])}")
    print(f"max_risk_score: {context['max_risk_score']:g}")
    print(f"signals: {len(context['signals'])}")
    for signal in context["signals"]:
        print(
            f"  {signal['tool']} {signal['rule_id'] or '-'} "
            f"{signal['category'] or '-'} line={signal['line'] or '-'} "
            f"severity={signal['severity'] or '-'} {signal['message'] or ''}"
        )
    print(f"estimated_source_tokens: {context['source_token_estimate']}")
    print(f"code_hash: {context['code_hash']}")
    print("hash_validation: valid (stale=false)")
    if show_source:
        print("\n[SOURCE]")
        print(context["source"])


def _print_agent_plan(plan: dict) -> None:
    summary = plan["summary"]
    print("[AGENT PLAN]")
    print(f"batches: {summary['batches']}")
    print(f"contexts: {summary['contexts']}")
    print(f"jobs: {summary['jobs']}")
    print(f"unrouted: {summary['unrouted']}")
    for category, count in summary["category_jobs"].items():
        print(f"{category} jobs: {count}")


def _print_agent_run(report: dict) -> None:
    summary = report["summary"]
    print(f"[AGENT] Backend: {summary['backend']}")
    for batch in report["batch_results"]:
        print(f"\nBatch {batch['batch_id']}")
        print(f"jobs: {batch['jobs']}")
        for agent_type, count in batch["agent_jobs"].items():
            print(f"{agent_type}: {count}")
    print("\n[AGENT] Summary")
    print(f"batches: {summary['batches']}")
    print(f"contexts: {summary['contexts']}")
    print(f"jobs: {summary['jobs']}")
    for agent_type, count in summary["agent_jobs"].items():
        print(f"{agent_type} jobs: {count}")
    for verdict, count in summary["verdicts"].items():
        print(f"{verdict}: {count}")
    print(f"mock_results: {summary['mock_results']}")
    print(f"input_tokens: {summary['input_tokens']}")
    print(f"output_tokens: {summary['output_tokens']}")
    print(f"estimated_input_tokens: {summary['estimated_input_tokens']}")


if __name__ == "__main__":
    raise SystemExit(main())
