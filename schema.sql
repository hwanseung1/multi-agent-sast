PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    language TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope TEXT,
    start_line INTEGER NOT NULL CHECK (start_line > 0),
    end_line INTEGER NOT NULL CHECK (end_line >= start_line),
    UNIQUE (file_id, name, kind, start_line)
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    symbol_id INTEGER REFERENCES symbols(id) ON DELETE SET NULL,
    chunk_type TEXT NOT NULL,
    start_line INTEGER NOT NULL CHECK (start_line > 0),
    end_line INTEGER NOT NULL CHECK (end_line >= start_line),
    code_hash TEXT NOT NULL,
    token_estimate INTEGER NOT NULL CHECK (token_estimate >= 0),
    UNIQUE (file_id, chunk_type, start_line, end_line, code_hash)
);

CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY,
    chunk_id INTEGER REFERENCES chunks(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    tool TEXT NOT NULL, rule_id TEXT, category TEXT, line INTEGER,
    severity TEXT, message TEXT,
    UNIQUE (file_id, tool, rule_id, line, message)
);

CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY,
    chunk_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    category TEXT NOT NULL, risk_score REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending', rationale TEXT,
    UNIQUE (chunk_id, category)
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    agent_type TEXT NOT NULL, verdict TEXT, confidence REAL,
    input_tokens INTEGER, output_tokens INTEGER, prompt_version TEXT,
    result_json TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    vulnerability_class TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL,
    evidence TEXT, confidence REAL, validated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (candidate_id, vulnerability_class, title),
    CHECK (validated IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_symbols_file_lines ON symbols(file_id, start_line, end_line);
CREATE INDEX IF NOT EXISTS idx_chunks_file_lines ON chunks(file_id, start_line, end_line);
CREATE INDEX IF NOT EXISTS idx_signals_chunk ON signals(chunk_id);
CREATE INDEX IF NOT EXISTS idx_candidates_risk ON candidates(risk_score DESC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_candidate ON agent_runs(candidate_id);
