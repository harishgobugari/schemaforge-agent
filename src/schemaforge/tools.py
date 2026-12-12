import duckdb

from schemaforge.guardrails import (
    BRONZE_DIR,
    resolve_bronze_path,
    validate_readonly_sql,
    validate_silver_target,
)

con = duckdb.connect(":memory:")


def list_raw_files() -> str:
    """List available CSV or Parquet files in the bronze ingestion folder."""
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(f.name for f in BRONZE_DIR.iterdir() if f.suffix in {".csv", ".parquet"})
    return f"Bronze files: {files}" if files else "No raw files found in data/bronze."


def profile_file(filename: str) -> str:
    """Inspect column names, inferred types, row count, and 5 sample rows of a bronze file."""
    try:
        path = resolve_bronze_path(filename)
        schema = con.execute(f"DESCRIBE SELECT * FROM '{path}'").fetchall()
        row_count = con.execute(f"SELECT COUNT(*) FROM '{path}'").fetchone()[0]
        sample = con.execute(f"SELECT * FROM '{path}' LIMIT 5").fetchall()
        return f"File: {filename} ({row_count} rows)\nSchema: {schema}\nSample rows: {sample}"
    except (ValueError, OSError, duckdb.Error) as e:
        return str(e)


def run_readonly_sql(query: str) -> str:
    """Execute a read-only SELECT/WITH SQL query in DuckDB to test transformations or check data quality.

    Args:
        query: Valid DuckDB SQL starting with SELECT, WITH, DESCRIBE, or SUMMARIZE.
    """
    try:
        validate_readonly_sql(query)
        rel = con.execute(query)
        cols = [d[0] for d in rel.description]
        rows = rel.fetchmany(25)
        return f"Columns: {cols}\nRows (max 25): {rows}"
    except ValueError as e:
        return str(e)
    except duckdb.Error as e:
        return f"SQL Execution Error: {e}"


def materialize_silver_parquet(table_name: str, select_query: str) -> str:
    """Write the output of a validated SELECT query into a clean Parquet file in the silver layer.

    Args:
        table_name: Target table name (alphanumeric and underscores only).
        select_query: Clean SELECT statement producing the silver dataset.
    """
    try:
        out_path = validate_silver_target(table_name, select_query)
        con.execute(f"COPY ({select_query}) TO '{out_path}' (FORMAT PARQUET)")
        count = con.execute(f"SELECT COUNT(*) FROM '{out_path}'").fetchone()[0]
        return f"Materialized {count} clean rows to {out_path}"
    except (ValueError, OSError, duckdb.Error) as e:
        return f"Materialization Error: {e}"


TOOL_REGISTRY = {
    "list_raw_files": list_raw_files,
    "profile_file": profile_file,
    "run_readonly_sql": run_readonly_sql,
    "materialize_silver_parquet": materialize_silver_parquet,
}