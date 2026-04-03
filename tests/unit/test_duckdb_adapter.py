from src.adapters.duckdb_adapter import DuckDBAdapter
from src.config import StatsDepth
from src.models.data_source import DataSource


def test_discovery_schema_and_stats(build_duckdb_db) -> None:
    db_path = build_duckdb_db("warehouse.duckdb", "duckdb_fixture.sql")
    source = DataSource(
        name="warehouse",
        rel_path="warehouse.duckdb",
        ds_type="duckdb",
        abs_path=str(db_path),
    )
    adapter = DuckDBAdapter()

    tables = adapter.discover_tables(source)
    assert "products" in tables
    assert "duckdb_internal" not in tables

    schema = adapter.get_table_schema(source, "products")
    names = [column.name for column in schema]
    assert names == ["id", "sku", "price", "created_at", "is_active"]
    price_schema = next(column for column in schema if column.name == "price")
    assert price_schema.comment == "Current unit price"

    row_count = adapter.get_row_count(source, "products")
    assert row_count == 3

    price_column = next(column for column in schema if column.name == "price")
    profile = adapter.get_column_profile(
        source, "products", price_column, sampling_limit=0, seed=11
    )
    assert profile.stats.min_value == 10.5
    assert profile.stats.max_value == 15.0
    assert profile.stats.distinct_count == 2
    assert profile.stats.histogram == []
    assert profile.stats.numeric_descriptive is None
    assert profile.harmonized_type == "number"

    extended_profile = adapter.get_column_profile(
        source,
        "products",
        price_column,
        sampling_limit=0,
        seed=11,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert len(extended_profile.stats.histogram) == 2
    assert extended_profile.stats.numeric_descriptive is not None
    assert extended_profile.stats.numeric_descriptive.sample_count == 2
    assert extended_profile.stats.numeric_descriptive.mean == 12.75

    table_profile = adapter.get_table_profile(
        source,
        "products",
        sampling_limit=0,
        seed=11,
    )
    assert table_profile.comment == "Product catalog table"
