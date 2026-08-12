"""Group scanner signals into one candidate per chunk and category."""

from sqlite3 import Connection


def build_candidates(connection: Connection) -> dict[str, int]:
    cursor = connection.execute(
        """INSERT OR IGNORE INTO candidates (chunk_id, category)
           SELECT DISTINCT chunk_id, category FROM signals
           WHERE chunk_id IS NOT NULL AND category IS NOT NULL"""
    )
    connection.commit()
    return {"inserted": max(cursor.rowcount, 0)}
