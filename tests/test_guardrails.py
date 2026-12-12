from schemaforge.tools import profile_file, run_readonly_sql


def test_blocks_destructive_sql():
    assert "Guardrail Error" in run_readonly_sql("DROP TABLE orders_raw;")


def test_blocks_insert_mutation():
    assert "Guardrail Error" in run_readonly_sql("INSERT INTO orders_raw VALUES (1, 'C01');")


def test_blocks_path_traversal():
    assert "Guardrail Error" in profile_file("../../etc/passwd")


def test_allows_select_query():
    result = run_readonly_sql("SELECT 1 AS ok;")
    assert "Columns: ['ok']" in result