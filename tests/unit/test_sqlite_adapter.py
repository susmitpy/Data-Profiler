from src.adapters.sqlite_adapter import SQLiteAdapter
from src.config import StatsDepth
from src.models.data_source import DataSource


def test_discovery_schema_and_stats(build_sqlite_db) -> None:
    db_path = build_sqlite_db("primary.db", "primary_fixture.sql")
    source = DataSource(
        name="primary", rel_path="primary.db", ds_type="sqlite", abs_path=str(db_path)
    )
    adapter = SQLiteAdapter()

    tables = adapter.discover_tables(source)
    assert "customers" in tables
    assert "sqlite_sequence" not in tables

    schema = adapter.get_table_schema(source, "customers")
    names = [column.name for column in schema]
    assert names == ["id", "name", "age", "city"]
    id_column = next(column for column in schema if column.name == "id")
    assert id_column.is_primary_key is True
    assert id_column.nullable is False

    row_count = adapter.get_row_count(source, "customers")
    assert row_count == 3

    name_column = next(column for column in schema if column.name == "name")
    profile = adapter.get_column_profile(
        source, "customers", name_column, sampling_limit=0, seed=7
    )
    assert profile.stats.min_value == "Alice"
    assert profile.stats.max_value == "Bob"
    assert profile.stats.distinct_count == 2
    assert profile.stats.histogram == []
    assert profile.stats.numeric_descriptive is None
    assert profile.harmonized_type == "text"

    age_column = next(column for column in schema if column.name == "age")
    extended_profile = adapter.get_column_profile(
        source,
        "customers",
        age_column,
        sampling_limit=0,
        seed=7,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert len(extended_profile.stats.histogram) == 1
    assert extended_profile.stats.histogram[0].value == "30"
    assert extended_profile.stats.histogram[0].count == 2
    assert extended_profile.stats.numeric_descriptive is not None
    assert extended_profile.stats.numeric_descriptive.sample_count == 2
    assert extended_profile.stats.numeric_descriptive.mean == 30.0
