"""Generate candidate signals with the project-local Semgrep rules."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from sqlite3 import Connection

from src.analyzers.ripgrep_scanner import _chunk_for_line
from src.source_files import C_CPP_SUFFIXES, iter_source_files

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RULE_FILE = PROJECT_ROOT / "rules" / "c_security.yml"


def _environment() -> dict[str, str]:
    """Keep Semgrep's incidental state out of a possibly read-only home."""
    environment = os.environ.copy()
    temp_root = Path(tempfile.gettempdir())
    environment.setdefault("SEMGREP_SETTINGS_FILE", str(temp_root / "bob-sast-semgrep-settings.yml"))
    environment.setdefault("SEMGREP_LOG_FILE", str(temp_root / "bob-sast-semgrep.log"))
    return environment


def _canonical_result_path(result_path: str, working_directory: Path) -> Path:
    """Resolve a Semgrep path relative to the directory Semgrep ran in."""
    path = Path(result_path).expanduser()
    if not path.is_absolute():
        path = working_directory / path
    return path.resolve()


def availability() -> tuple[bool, str | None]:
    executable = shutil.which("semgrep")
    if not executable:
        return False, None
    result = subprocess.run(
        [executable, "scan", "--disable-version-check", "--version"],
        capture_output=True, text=True, check=False, env=_environment(),
    )
    return result.returncode == 0, result.stdout.strip() or result.stderr.strip() or None


def _command(executable: str, root: Path, local_rules: Path, target_mode: str) -> list[str]:
    command = [
        executable, "scan", "--config", str(local_rules), "--json",
        "--metrics=off", "--disable-version-check",
    ]
    if target_mode == "explicit":
        command.extend(str(path) for path in iter_source_files(root))
    elif target_mode == "repository":
        command.append("--no-git-ignore")
        for suffix in C_CPP_SUFFIXES:
            command.extend(("--include", f"*{suffix}"))
        command.append(str(root))
    else:
        raise ValueError(f"Unknown Semgrep target mode: {target_mode}")
    return command


def scan(
    connection: Connection,
    target: str | Path,
    rule_file: str | Path = DEFAULT_RULE_FILE,
    target_mode: str = "explicit",
) -> dict[str, int | bool]:
    """Run local rules and return raw, mapped, inserted, and unmapped counts.

    ``hits`` is retained as the mapped-hit count for compatibility. A hit is
    mapped only after its file and containing chunk are found in the database.
    """
    executable = shutil.which("semgrep")
    if not executable:
        return {"available": False, "hits": 0, "inserted": 0, "unmapped": 0}
    root = Path(target).expanduser().resolve()
    local_rules = Path(rule_file).expanduser().resolve()
    if not root.is_dir() or not local_rules.is_file():
        raise ValueError("Semgrep target and local rule file must exist")
    if not any(iter_source_files(root)):
        print("[SEMGREP] raw_hits=0 mapped_hits=0 inserted=0 unmapped=0")
        return {
            "available": True, "raw_hits": 0, "mapped_hits": 0,
            "hits": 0, "inserted": 0, "unmapped": 0,
        }
    working_directory = PROJECT_ROOT.resolve()
    result = subprocess.run(
        _command(executable, root, local_rules, target_mode),
        cwd=working_directory,
        capture_output=True, text=True, check=False, env=_environment(),
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"semgrep failed: {result.stderr.strip()}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"semgrep returned invalid JSON (returncode={result.returncode}, "
            f"stdout_chars={len(result.stdout)}): {result.stderr.strip()}"
        ) from exc

    raw_results = payload.get("results", [])
    if not isinstance(raw_results, list):
        raise RuntimeError("semgrep JSON field 'results' is not an array")

    inserted = mapped_hits = unmapped = 0
    for finding in raw_results:
        path = _canonical_result_path(finding["path"], working_directory)
        line = int(finding["start"]["line"])
        file_row = connection.execute("SELECT id FROM files WHERE path=?", (str(path),)).fetchone()
        if not file_row:
            unmapped += 1
            print(f"[SEMGREP][WARN] unmapped path={path} line={line} reason=file-not-indexed")
            continue
        file_id = int(file_row["id"])
        chunk_id = _chunk_for_line(connection, file_id, line)
        if chunk_id is None:
            unmapped += 1
            print(f"[SEMGREP][WARN] unmapped path={path} line={line} reason=chunk-not-found")
            continue
        extra = finding.get("extra", {})
        metadata = extra.get("metadata") or {}
        rule_id = finding["check_id"]
        category = metadata.get("category", "unknown")
        severity = str(extra.get("severity", "WARNING")).lower()
        message = extra.get("message", rule_id)
        mapped_hits += 1
        cursor = connection.execute(
            """INSERT OR IGNORE INTO signals
               (chunk_id,file_id,tool,rule_id,category,line,severity,message)
               VALUES (?,?,?,?,?,?,?,?)""",
            (chunk_id, file_id, "semgrep", rule_id, category, line, severity, message),
        )
        inserted += max(cursor.rowcount, 0)
    connection.commit()
    raw_hits = len(raw_results)
    print(
        f"[SEMGREP] raw_hits={raw_hits} mapped_hits={mapped_hits} "
        f"inserted={inserted} unmapped={unmapped}"
    )
    return {
        "available": True,
        "raw_hits": raw_hits,
        "mapped_hits": mapped_hits,
        "hits": mapped_hits,
        "inserted": inserted,
        "unmapped": unmapped,
    }
