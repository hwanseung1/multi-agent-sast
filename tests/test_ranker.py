from src.candidate.ranker import rank_candidates
from src.db import get_connection, init_db


def test_ranker_is_deterministic(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,'/x.c','C',1,'hash')")
        connection.execute("INSERT INTO chunks VALUES(1,1,NULL,'function_definition',1,2,'hash',2)")
        connection.execute("INSERT INTO candidates(chunk_id,category) VALUES(1,'memory')")
        connection.execute("INSERT INTO signals VALUES(1,1,1,'ripgrep','rg-strcpy','memory',1,'high','x')")
        connection.execute("INSERT INTO signals VALUES(2,1,1,'semgrep','c-strcpy-use','memory',1,'warning','y')")
        rank_candidates(connection)
        first = connection.execute("SELECT risk_score FROM candidates").fetchone()[0]
        rank_candidates(connection)
        second = connection.execute("SELECT risk_score FROM candidates").fetchone()[0]
        assert first == second == 9
