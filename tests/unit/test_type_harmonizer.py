from src.type_harmonizer import harmonize_declared_type


def test_sqlite_mappings() -> None:
    assert harmonize_declared_type("sqlite", "INTEGER") == "integer"
    assert harmonize_declared_type("sqlite", "REAL") == "number"
    assert harmonize_declared_type("sqlite", "TEXT") == "text"
    assert harmonize_declared_type("sqlite", "BLOB") == "binary"


def test_duckdb_mappings() -> None:
    assert harmonize_declared_type("duckdb", "BIGINT") == "integer"
    assert harmonize_declared_type("duckdb", "DOUBLE") == "number"
    assert harmonize_declared_type("duckdb", "TIMESTAMP") == "datetime"
    assert harmonize_declared_type("duckdb", "BOOLEAN") == "boolean"


def test_unknown_mapping_fallback() -> None:
    assert harmonize_declared_type("duckdb", "INTERVAL") == "unknown"
    assert harmonize_declared_type("sqlite", None) == "unknown"


def test_snowflake_mappings() -> None:
    assert harmonize_declared_type("snowflake", "NUMBER(10,2)") == "number"
    assert harmonize_declared_type("snowflake", "BOOLEAN") == "boolean"
    assert harmonize_declared_type("snowflake", "TIMESTAMP_NTZ") == "datetime"
    assert harmonize_declared_type("snowflake", "VARBINARY") == "binary"


def test_databricks_mappings() -> None:
    assert harmonize_declared_type("databricks", "BIGINT") == "integer"
    assert harmonize_declared_type("databricks", "DOUBLE") == "number"
    assert harmonize_declared_type("databricks", "TIMESTAMP") == "datetime"
    assert harmonize_declared_type("databricks", "STRING") == "text"
