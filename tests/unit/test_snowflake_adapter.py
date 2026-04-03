from src.adapters.snowflake_adapter import SnowflakeAdapter
from src.config import DistinctCountMode, StatsDepth
from src.models.data_source import DataSource


class _FakeCursor:
    def __init__(self) -> None:
        self._rows: list[tuple[object, ...]] = []

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        if (
            "FROM information_schema.tables" in query
            and "table_type = 'BASE TABLE'" in query
        ):
            self._rows = [
                ("PUBLIC", "CUSTOMERS"),
                ("SALES", "ORDERS"),
            ]
            return

        if "FROM information_schema.columns" in query:
            self._rows = [
                ("ID", "NUMBER", "NO", None, "Primary key"),
                ("AGE", "NUMBER", "YES", None, "Age in years"),
            ]
            return

        if "constraint_type = 'PRIMARY KEY'" in query:
            self._rows = [("ID",)]
            return

        if "COUNT(*) AS row_count" in query:
            self._rows = [(3,)]
            return

        if 'MIN("AGE")' in query and "APPROX_COUNT_DISTINCT" in query:
            self._rows = [(30, 31, 2, 1)]
            return

        if "bucket_count" in query:
            self._rows = [("30", 2)]
            return

        if "PERCENTILE_CONT(0.25)" in query:
            self._rows = [(2, 30.5, 0.5, 30.5, 30.0, 31.0)]
            return

        if "SELECT comment FROM information_schema.tables" in query:
            self._rows = [("Customer table",)]
            return

        self._rows = []

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[object, ...] | None:
        if not self._rows:
            return None
        return self._rows[0]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class _FakeConnection:
    def cursor(self) -> _FakeCursor:
        return _FakeCursor()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _mock_credential(_path: str, _cred_id: str) -> dict[str, str]:
    return {"account_id": "acct", "login": "user", "password": "pw"}


def test_discovery_schema_and_stats(monkeypatch) -> None:
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", "unused.json")

    def _fake_connect(**_kwargs):
        return _FakeConnection()

    monkeypatch.setattr(
        "src.adapters.snowflake_adapter.load_snowflake_credential",
        _mock_credential,
    )
    monkeypatch.setattr("snowflake.connector.connect", _fake_connect)

    source = DataSource(
        name="sf",
        ds_type="snowflake",
        abs_path="snowflake://analytics",
        db="analytics",
        cred_id="snow_ok",
    )
    adapter = SnowflakeAdapter(distinct_count_mode=DistinctCountMode.APPROXIMATE)

    tables = adapter.discover_tables(source)
    assert tables == ["PUBLIC.CUSTOMERS", "SALES.ORDERS"]

    schema = adapter.get_table_schema(source, "PUBLIC.CUSTOMERS")
    assert [column.name for column in schema] == ["ID", "AGE"]
    assert schema[0].is_primary_key is True
    assert schema[1].comment == "Age in years"

    row_count = adapter.get_row_count(source, "PUBLIC.CUSTOMERS")
    assert row_count == 3

    age_schema = next(column for column in schema if column.name == "AGE")
    profile = adapter.get_column_profile(
        source,
        "PUBLIC.CUSTOMERS",
        age_schema,
        sampling_limit=10,
        seed=5,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert profile.harmonized_type == "number"
    assert profile.stats.distinct_count == 2
    assert profile.stats.histogram[0].value == "30"
    assert profile.stats.numeric_descriptive is not None
    assert profile.stats.numeric_descriptive.sample_count == 2

    table_profile = adapter.get_table_profile(
        source,
        "PUBLIC.CUSTOMERS",
        sampling_limit=10,
        seed=5,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert table_profile.comment == "Customer table"


def test_connect_uses_plain_database(monkeypatch) -> None:
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", "unused.json")
    connect_kwargs: dict[str, str] = {}

    def _fake_connect(**kwargs):
        connect_kwargs.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr(
        "src.adapters.snowflake_adapter.load_snowflake_credential",
        _mock_credential,
    )
    monkeypatch.setattr("snowflake.connector.connect", _fake_connect)

    source = DataSource(
        name="sf",
        ds_type="snowflake",
        abs_path="snowflake://analytics",
        db="analytics",
        cred_id="snow_ok",
    )
    adapter = SnowflakeAdapter()

    adapter.discover_tables(source)

    assert connect_kwargs["database"] == '"analytics"'
    assert "schema" not in connect_kwargs


def test_connect_uses_schema_prefixed_database(monkeypatch) -> None:
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", "unused.json")
    connect_kwargs: dict[str, str] = {}

    def _fake_connect(**kwargs):
        connect_kwargs.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr(
        "src.adapters.snowflake_adapter.load_snowflake_credential",
        _mock_credential,
    )
    monkeypatch.setattr("snowflake.connector.connect", _fake_connect)

    source = DataSource(
        name="sf",
        ds_type="snowflake",
        abs_path="snowflake://PUBLIC.analytics",
        db="PUBLIC.analytics",
        cred_id="snow_ok",
    )
    adapter = SnowflakeAdapter()

    adapter.discover_tables(source)

    assert connect_kwargs["database"] == '"analytics"'
    assert connect_kwargs["schema"] == "PUBLIC"
