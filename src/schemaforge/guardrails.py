import re
from pathlib import Path

BRONZE_DIR = Path("./data/bronze").resolve()
SILVER_DIR = Path("./data/silver").resolve()


def resolve_bronze_path(filename: str) -> Path:
    """Ensure requested file stays strictly inside data/bronze."""
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    target = (BRONZE_DIR / filename).resolve()
    if not str(target).startswith(str(BRONZE_DIR)):
        raise ValueError(f"Guardrail Error: '{filename}' escapes bronze directory.")
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"Error: '{filename}' not found in data/bronze.")
    return target


def validate_readonly_sql(query: str) -> None:
    """Allow only read-only analytical statements."""
    cleaned = query.strip().lstrip("(")
    if not re.match(r"^(SELECT|WITH|DESCRIBE|SUMMARIZE)\b", cleaned, re.IGNORECASE):
        raise ValueError(
            "Guardrail Error: Only read-only SELECT, WITH, DESCRIBE, or SUMMARIZE queries are allowed."
        )


def validate_silver_target(table_name: str, select_query: str) -> Path:
    """Validate target table naming and SELECT query before materializing Parquet."""
    if not re.match(r"^[a-zA-Z0-9_]+$", table_name):
        raise ValueError("Error: table_name must contain only letters, numbers, and underscores.")
    if not re.match(r"^(SELECT|WITH)\b", select_query.strip().lstrip("("), re.IGNORECASE):
        raise ValueError("Error: select_query must start with SELECT or WITH.")
    SILVER_DIR.mkdir(parents=True, exist_ok=True)
    return SILVER_DIR / f"{table_name}.parquet"