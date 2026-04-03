import re


def harmonize_declared_type(engine: str, declared_type: str | None) -> str:
    normalized = (declared_type or "").strip().lower()
    if not normalized:
        return "unknown"

    if engine == "sqlite":
        return _harmonize_sqlite(normalized)
    if engine == "duckdb":
        return _harmonize_duckdb(normalized)
    if engine == "snowflake":
        return _harmonize_snowflake(normalized)
    if engine == "databricks":
        return _harmonize_databricks(normalized)
    return "unknown"


def _harmonize_sqlite(normalized: str) -> str:
    if any(token in normalized for token in ("int",)):
        return "integer"
    if any(token in normalized for token in ("real", "floa", "doub", "numeric", "dec")):
        return "number"
    if "bool" in normalized:
        return "boolean"
    if "date" in normalized and "time" in normalized:
        return "datetime"
    if "date" in normalized:
        return "date"
    if "time" in normalized:
        return "time"
    if any(token in normalized for token in ("char", "clob", "text", "varchar")):
        return "text"
    if "blob" in normalized or "binary" in normalized:
        return "binary"
    return "unknown"


def _harmonize_duckdb(normalized: str) -> str:
    if normalized in (
        "tinyint",
        "smallint",
        "integer",
        "int",
        "bigint",
        "hugeint",
        "ubigint",
    ):
        return "integer"
    if normalized in ("float", "double", "real", "decimal", "numeric"):
        return "number"
    if normalized in ("boolean", "bool"):
        return "boolean"
    if normalized in ("timestamp", "timestamptz", "datetime"):
        return "datetime"
    if normalized == "date":
        return "date"
    if normalized in ("time", "timetz"):
        return "time"
    if normalized in ("varchar", "char", "text", "string"):
        return "text"
    if normalized in ("blob", "bytea", "varbinary", "binary"):
        return "binary"
    if re.search(
        r"\b(tinyint|smallint|bigint|hugeint|ubigint|int|integer)\b", normalized
    ):
        return "integer"
    if any(
        token in normalized for token in ("dec", "numeric", "double", "float", "real")
    ):
        return "number"
    if any(token in normalized for token in ("char", "text", "string")):
        return "text"
    return "unknown"


def _harmonize_snowflake(normalized: str) -> str:
    if any(
        token in normalized
        for token in (
            "number",
            "decimal",
            "numeric",
            "float",
            "double",
            "real",
        )
    ):
        return "number"
    if any(
        token in normalized
        for token in ("int", "byteint", "smallint", "bigint", "integer")
    ):
        return "integer"
    if any(token in normalized for token in ("varchar", "char", "text", "string")):
        return "text"
    if "boolean" in normalized or normalized == "bool":
        return "boolean"
    if "timestamp" in normalized or "datetime" in normalized:
        return "datetime"
    if normalized == "date":
        return "date"
    if normalized.startswith("time"):
        return "time"
    if "binary" in normalized or normalized in {"blob", "varbinary"}:
        return "binary"
    return "unknown"


def _harmonize_databricks(normalized: str) -> str:
    if normalized in {
        "tinyint",
        "smallint",
        "int",
        "integer",
        "bigint",
        "long",
    }:
        return "integer"
    if normalized in {"float", "double", "decimal", "numeric", "real"}:
        return "number"
    if normalized in {"string", "varchar", "char", "text"}:
        return "text"
    if normalized in {"boolean", "bool"}:
        return "boolean"
    if normalized in {"timestamp", "timestamp_ntz", "datetime"}:
        return "datetime"
    if normalized == "date":
        return "date"
    if normalized.startswith("time"):
        return "time"
    if normalized in {"binary", "varbinary", "blob"}:
        return "binary"

    if re.search(r"\b(tinyint|smallint|bigint|int|integer|long)\b", normalized):
        return "integer"
    if any(
        token in normalized for token in ("dec", "numeric", "double", "float", "real")
    ):
        return "number"
    if any(token in normalized for token in ("char", "text", "string", "varchar")):
        return "text"
    return "unknown"
