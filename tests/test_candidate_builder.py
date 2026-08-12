from src.candidate.builder import build_candidates
from src.db import get_connection, init_db


def test_builder_groups_chunk_and_category_idempotently(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,'/x.c','C',1,'hash')")
        connection.execute("INSERT INTO chunks VALUES(1,1,NULL,'function_definition',1,2,'hash',2)")
        connection.execute("INSERT INTO signals VALUES(1,1,1,'ripgrep','rg-memcpy','memory',1,'medium','x')")
        connection.execute("INSERT INTO signals VALUES(2,1,1,'semgrep','c-memcpy-use','memory',1,'info','y')")
        assert build_candidates(connection)["inserted"] == 1
        assert build_candidates(connection)["inserted"] == 0
        assert connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1
