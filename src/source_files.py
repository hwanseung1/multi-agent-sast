"""Shared C/C++ source-file policy for indexing and scanning."""

from __future__ import annotations

from pathlib import Path

C_CPP_SUFFIXES = (".c", ".cc", ".cpp", ".cxx")
C_CPP_SUFFIX_SET = frozenset(C_CPP_SUFFIXES)
C_CPP_LANGUAGES = {
    ".c": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
}


def iter_source_files(root: Path):
    """Yield canonical supported source paths in deterministic order."""
    yield from sorted(
        path.resolve()
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in C_CPP_SUFFIX_SET
    )
