import math
import statistics
from collections.abc import Sequence


def quote_identifier(identifier: str, engine: str = "sqlite") -> str:
    if engine == "databricks":
        escaped = identifier.replace("`", "``")
        return f"`{escaped}`"

    escaped = identifier.replace('"', '""')
    return f'"{escaped}"'


def quote_table_identifier(table_name: str, engine: str = "sqlite") -> str:
    if "." not in table_name:
        return quote_identifier(table_name, engine)
    return ".".join(quote_identifier(part, engine) for part in table_name.split("."))


def build_table_source_query(
    table_name: str,
    sampling_limit: int,
    seed: int,
    engine: str = "sqlite",
) -> str:
    quoted_table = quote_table_identifier(table_name, engine)
    if sampling_limit == 0:
        return f"SELECT * FROM {quoted_table}"

    if engine == "duckdb":
        return (
            f"SELECT * FROM {quoted_table} "
            f"USING SAMPLE reservoir({sampling_limit} ROWS) REPEATABLE({seed})"
        )

    if engine == "sqlite":
        # Prefer predicate-based rowid sampling to avoid global sorting cost.
        return (
            "WITH bounds AS "
            f"(SELECT MAX(rowid) AS max_rowid FROM {quoted_table}) "
            f"SELECT * FROM {quoted_table} "
            "WHERE rowid IS NOT NULL "
            "AND ABS(((rowid * 1103515245 + "
            f"{seed}) % 2147483647)) <= "
            "COALESCE((SELECT CASE "
            "WHEN max_rowid IS NULL OR max_rowid <= 0 THEN 0 "
            f"WHEN max_rowid <= {sampling_limit} THEN 2147483647 "
            f"ELSE CAST(({sampling_limit} * 2147483647.0) / max_rowid AS INTEGER) "
            "END FROM bounds), 0) "
            f"LIMIT {sampling_limit}"
        )

    if engine == "snowflake":
        return (
            f"SELECT * FROM {quoted_table} "
            "ORDER BY HASH(TO_JSON(OBJECT_CONSTRUCT_KEEP_NULL(*)), "
            f"{seed}) "
            f"LIMIT {sampling_limit}"
        )

    if engine == "databricks":
        return (
            f"SELECT * FROM {quoted_table} ORDER BY rand({seed}) LIMIT {sampling_limit}"
        )

    return (
        f"SELECT * FROM {quoted_table} "
        f"ORDER BY ((rowid * 1103515245 + {seed}) % 2147483647) "
        f"LIMIT {sampling_limit}"
    )


def build_column_stats_query(
    table_name: str,
    column_name: str,
    sampling_limit: int,
    seed: int,
    engine: str = "sqlite",
    approximate_distinct: bool = False,
) -> str:
    quoted_column = quote_identifier(column_name, engine)
    table_source = build_table_source_query(table_name, sampling_limit, seed, engine)
    distinct_expr = f"COUNT(DISTINCT {quoted_column})"
    if approximate_distinct and engine in {"duckdb", "snowflake", "databricks"}:
        distinct_expr = f"APPROX_COUNT_DISTINCT({quoted_column})"
    return (
        "SELECT "
        f"MIN({quoted_column}) AS min_value, "
        f"MAX({quoted_column}) AS max_value, "
        f"{distinct_expr} AS distinct_count, "
        f"SUM(CASE WHEN {quoted_column} IS NULL THEN 1 ELSE 0 END) AS null_count "
        f"FROM ({table_source}) AS sampled"
    )


def build_column_histogram_query(
    table_name: str,
    column_name: str,
    sampling_limit: int,
    seed: int,
    *,
    max_buckets: int = 10,
    engine: str = "sqlite",
) -> str:
    quoted_column = quote_identifier(column_name, engine)
    table_source = build_table_source_query(table_name, sampling_limit, seed, engine)
    return (
        "SELECT "
        f"CAST({quoted_column} AS TEXT) AS bucket_value, "
        "COUNT(*) AS bucket_count "
        f"FROM ({table_source}) AS sampled "
        f"WHERE {quoted_column} IS NOT NULL "
        "GROUP BY bucket_value "
        "ORDER BY bucket_count DESC, bucket_value ASC "
        f"LIMIT {max_buckets}"
    )


def build_non_null_values_query(
    table_name: str,
    column_name: str,
    sampling_limit: int,
    seed: int,
    engine: str = "sqlite",
) -> str:
    quoted_column = quote_identifier(column_name, engine)
    table_source = build_table_source_query(table_name, sampling_limit, seed, engine)
    return (
        f"SELECT {quoted_column} AS value "
        f"FROM ({table_source}) AS sampled "
        f"WHERE {quoted_column} IS NOT NULL"
    )


def build_numeric_descriptive_query(
    table_name: str,
    column_name: str,
    sampling_limit: int,
    seed: int,
    engine: str = "duckdb",
) -> str:
    quoted_column = quote_identifier(column_name, engine)
    table_source = build_table_source_query(table_name, sampling_limit, seed, engine)
    if engine == "snowflake":
        return (
            "SELECT "
            f"COUNT({quoted_column}) AS sample_count, "
            f"AVG(CAST({quoted_column} AS DOUBLE)) AS mean, "
            f"STDDEV_POP(CAST({quoted_column} AS DOUBLE)) AS stddev, "
            f"MEDIAN(CAST({quoted_column} AS DOUBLE)) AS median, "
            "PERCENTILE_CONT(0.25) WITHIN GROUP "
            f"(ORDER BY CAST({quoted_column} AS DOUBLE)) AS p25, "
            "PERCENTILE_CONT(0.75) WITHIN GROUP "
            f"(ORDER BY CAST({quoted_column} AS DOUBLE)) AS p75 "
            f"FROM ({table_source}) AS sampled "
            f"WHERE {quoted_column} IS NOT NULL"
        )

    if engine == "databricks":
        return (
            "SELECT "
            f"COUNT({quoted_column}) AS sample_count, "
            f"AVG(CAST({quoted_column} AS DOUBLE)) AS mean, "
            f"STDDEV_POP(CAST({quoted_column} AS DOUBLE)) AS stddev, "
            f"PERCENTILE_APPROX(CAST({quoted_column} AS DOUBLE), 0.5) AS median, "
            f"PERCENTILE_APPROX(CAST({quoted_column} AS DOUBLE), 0.25) AS p25, "
            f"PERCENTILE_APPROX(CAST({quoted_column} AS DOUBLE), 0.75) AS p75 "
            f"FROM ({table_source}) AS sampled "
            f"WHERE {quoted_column} IS NOT NULL"
        )

    return (
        "SELECT "
        f"COUNT({quoted_column}) AS sample_count, "
        f"AVG(CAST({quoted_column} AS DOUBLE)) AS mean, "
        f"STDDEV_POP(CAST({quoted_column} AS DOUBLE)) AS stddev, "
        f"MEDIAN(CAST({quoted_column} AS DOUBLE)) AS median, "
        f"QUANTILE_CONT(CAST({quoted_column} AS DOUBLE), 0.25) AS p25, "
        f"QUANTILE_CONT(CAST({quoted_column} AS DOUBLE), 0.75) AS p75 "
        f"FROM ({table_source}) AS sampled "
        f"WHERE {quoted_column} IS NOT NULL"
    )


def percentile(values: Sequence[float], p: float) -> float | None:
    if not values:
        return None
    sorted_values = sorted(values)
    rank = (len(sorted_values) - 1) * p
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return sorted_values[lower]
    weight = rank - lower
    return (sorted_values[lower] * (1 - weight)) + (sorted_values[upper] * weight)


def compute_numeric_descriptive(
    values: Sequence[float],
) -> dict[str, float | int | None]:
    if not values:
        return {
            "sample_count": 0,
            "mean": None,
            "stddev": None,
            "median": None,
            "p25": None,
            "p75": None,
        }
    return {
        "sample_count": len(values),
        "mean": statistics.fmean(values),
        "stddev": statistics.pstdev(values) if len(values) > 1 else 0.0,
        "median": statistics.median(values),
        "p25": percentile(values, 0.25),
        "p75": percentile(values, 0.75),
    }
