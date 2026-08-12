"""Deterministic candidate priority scoring (not CVSS or a finding severity)."""

from sqlite3 import Connection

HIGH_RISK_THRESHOLD = 7
TOOL_POINTS = {"semgrep": 3, "ripgrep": 1}
BOTH_TOOLS_BONUS = 2
RULE_BONUSES = {
    "dangerous_sink": 4,
    "unsafe_string": 3,
    "memory_copy": 2,
    "integer_logic": 2,
}


def _rule_bonus(rule_id: str, category: str) -> int:
    value = rule_id.lower()
    if any(name in value for name in ("system", "popen", "exec")):
        return RULE_BONUSES["dangerous_sink"]
    if any(name in value for name in ("strcpy", "sprintf", "vsprintf")):
        return RULE_BONUSES["unsafe_string"]
    if any(name in value for name in ("memcpy", "memmove")):
        return RULE_BONUSES["memory_copy"]
    if category == "integer_logic":
        return RULE_BONUSES["integer_logic"]
    return 0


def score_signals(signals) -> float:
    tools = {row["tool"] for row in signals}
    score = sum(TOOL_POINTS.get(tool, 0) for tool in tools)
    if {"ripgrep", "semgrep"} <= tools:
        score += BOTH_TOOLS_BONUS
    # A risky construct receives its semantic bonus once even if both tools report it.
    bonuses = {_rule_bonus(row["rule_id"] or "", row["category"] or "") for row in signals}
    score += sum(point for point in bonuses if point)
    return float(score)


def rank_candidates(connection: Connection) -> dict[str, int]:
    candidates = connection.execute("SELECT id, chunk_id, category FROM candidates").fetchall()
    for candidate in candidates:
        signals = connection.execute(
            "SELECT tool,rule_id,category FROM signals WHERE chunk_id=? AND category=?",
            (candidate["chunk_id"], candidate["category"]),
        ).fetchall()
        connection.execute(
            "UPDATE candidates SET risk_score=?, rationale=? WHERE id=?",
            (score_signals(signals), "deterministic Phase 1B candidate priority score", candidate["id"]),
        )
    connection.commit()
    return {"ranked": len(candidates)}
