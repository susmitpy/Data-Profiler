from src.stats_engine import (
    build_column_histogram_query,
    build_column_stats_query,
    build_non_null_values_query,
    build_numeric_descriptive_query,
    build_table_source_query,
    compute_numeric_descriptive,
)


def test_full_scan_query() -> None:
    query = build_table_source_query("customers", sampling_limit=0, seed=1)
    assert "LIMIT" not in query


def test_sample_query_contains_limit() -> None:
    query = build_table_source_query(
        "customers", sampling_limit=10, seed=1, engine="sqlite"
    )
    assert "LIMIT 10" in query
    assert "WHERE rowid IS NOT NULL" in query


def test_sample_query_changes_with_seed() -> None:
    left = build_table_source_query("customers", sampling_limit=10, seed=1)
    right = build_table_source_query("customers", sampling_limit=10, seed=99)
    assert left != right


def test_duckdb_sample_query_uses_reservoir_sampling() -> None:
    query = build_table_source_query(
        "customers", sampling_limit=10, seed=1, engine="duckdb"
    )
    assert "USING SAMPLE reservoir(10 ROWS)" in query
    assert "REPEATABLE(1)" in query


def test_snowflake_sample_query_uses_seeded_hash_order() -> None:
    query = build_table_source_query(
        "customers", sampling_limit=10, seed=3, engine="snowflake"
    )
    assert "OBJECT_CONSTRUCT_KEEP_NULL" in query
    assert "HASH" in query
    assert "LIMIT 10" in query


def test_databricks_sample_query_uses_seeded_rand_order() -> None:
    query = build_table_source_query(
        "customers", sampling_limit=10, seed=4, engine="databricks"
    )
    assert "ORDER BY rand(4)" in query
    assert "LIMIT 10" in query


def test_column_stats_query_shape() -> None:
    query = build_column_stats_query(
        "customers", "name", sampling_limit=5, seed=1, engine="duckdb"
    )
    assert "COUNT(DISTINCT" in query
    assert "null_count" in query


def test_duckdb_approx_distinct_query_shape() -> None:
    query = build_column_stats_query(
        "customers",
        "name",
        sampling_limit=5,
        seed=1,
        engine="duckdb",
        approximate_distinct=True,
    )
    assert "APPROX_COUNT_DISTINCT" in query


def test_snowflake_approx_distinct_query_shape() -> None:
    query = build_column_stats_query(
        "customers",
        "name",
        sampling_limit=5,
        seed=1,
        engine="snowflake",
        approximate_distinct=True,
    )
    assert "APPROX_COUNT_DISTINCT" in query


def test_databricks_approx_distinct_query_shape() -> None:
    query = build_column_stats_query(
        "customers",
        "name",
        sampling_limit=5,
        seed=1,
        engine="databricks",
        approximate_distinct=True,
    )
    assert "APPROX_COUNT_DISTINCT" in query


def test_histogram_query_shape() -> None:
    query = build_column_histogram_query(
        "customers",
        "city",
        sampling_limit=5,
        seed=1,
        engine="sqlite",
    )
    assert "bucket_count" in query
    assert "GROUP BY" in query
    assert "LIMIT 10" in query


def test_non_null_values_query_shape() -> None:
    query = build_non_null_values_query(
        "customers",
        "age",
        sampling_limit=5,
        seed=1,
        engine="duckdb",
    )
    assert "AS value" in query
    assert "IS NOT NULL" in query


def test_numeric_descriptive_query_shape() -> None:
    query = build_numeric_descriptive_query(
        "customers", "age", sampling_limit=5, seed=1, engine="duckdb"
    )
    assert "STDDEV_POP" in query
    assert "QUANTILE_CONT" in query


def test_snowflake_numeric_descriptive_query_shape() -> None:
    query = build_numeric_descriptive_query(
        "customers", "age", sampling_limit=5, seed=1, engine="snowflake"
    )
    assert "PERCENTILE_CONT(0.25)" in query
    assert "WITHIN GROUP" in query


def test_databricks_numeric_descriptive_query_shape() -> None:
    query = build_numeric_descriptive_query(
        "customers", "age", sampling_limit=5, seed=1, engine="databricks"
    )
    assert "PERCENTILE_APPROX" in query


def test_compute_numeric_descriptive() -> None:
    stats = compute_numeric_descriptive([10.0, 10.0, 20.0])
    assert stats["sample_count"] == 3
    assert stats["mean"] == 40.0 / 3.0
    assert stats["median"] == 10.0
    assert stats["p25"] == 10.0
    assert stats["p75"] == 15.0
