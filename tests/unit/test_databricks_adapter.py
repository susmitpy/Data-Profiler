from src.adapters.databricks_adapter import DatabricksAdapter
from src.config import DistinctCountMode, StatsDepth
from src.models.data_source import DataSource


class _FakeCursor:
    def __init__(self) -> None:
        self._rows: list[tuple[object, ...]] = []
        self._first_approx = True

    def execute(self, query: str) -> None:
        if "FROM information_schema.tables" in query and "table_type IN" in query:
            self._rows = [("bakehouse", "orders")]
            return

        if "FROM information_schema.columns" in query:
            self._rows = [
                ("id", "BIGINT", "NO", None, "pk"),
                ("amount", "DOUBLE", "YES", None, "Order amount"),
            ]
            return

        if "constraint_type = 'PRIMARY KEY'" in query:
            self._rows = [("id",)]
            return

        if "SELECT comment FROM information_schema.tables" in query:
            self._rows = [("Orders table",)]
            return

        if "COUNT(*) AS row_count" in query:
            self._rows = [(3,)]
            return

        if "MIN(`amount`)" in query and "APPROX_COUNT_DISTINCT" in query:
            if self._first_approx:
                self._first_approx = False
                raise RuntimeError("approx unavailable")
            self._rows = [(10.0, 20.0, 2, 1)]
            return

        if "MIN(`amount`)" in query and "COUNT(DISTINCT" in query:
            self._rows = [(10.0, 20.0, 2, 1)]
            return

        if "bucket_count" in query:
            self._rows = [("10.0", 2)]
            return

        if "PERCENTILE_APPROX" in query:
            self._rows = [(2, 15.0, 5.0, 15.0, 10.0, 20.0)]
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
    return {
        "server_hostname": "dbc.example.com",
        "http_path": "/sql/1.0/warehouses/abc",
        "access_token": "token",
    }


def test_discovery_schema_and_stats(monkeypatch) -> None:
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", "unused.json")

    def _fake_connect(**_kwargs):
        return _FakeConnection()

    monkeypatch.setattr(
        "src.adapters.databricks_adapter.load_databricks_credential",
        _mock_credential,
    )
    monkeypatch.setattr("src.adapters.databricks_adapter.sql.connect", _fake_connect)

    source = DataSource(
        name="dbx",
        ds_type="databricks",
        abs_path="databricks://samples.bakehouse",
        db="samples.bakehouse",
        cred_id="dbx_cred",
        catalog="samples",
        schema="bakehouse",
    )
    adapter = DatabricksAdapter(distinct_count_mode=DistinctCountMode.APPROXIMATE)

    tables = adapter.discover_tables(source)
    assert tables == ["bakehouse.orders"]

    schema = adapter.get_table_schema(source, "bakehouse.orders")
    assert [column.name for column in schema] == ["id", "amount"]
    assert schema[0].is_primary_key is True
    assert schema[1].comment == "Order amount"

    row_count = adapter.get_row_count(source, "bakehouse.orders")
    assert row_count == 3

    amount_schema = next(column for column in schema if column.name == "amount")
    profile = adapter.get_column_profile(
        source,
        "bakehouse.orders",
        amount_schema,
        sampling_limit=10,
        seed=5,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert profile.harmonized_type == "number"
    assert profile.stats.distinct_count == 2
    assert profile.stats.histogram[0].value == "10.0"
    assert profile.stats.numeric_descriptive is not None
    assert profile.stats.numeric_descriptive.sample_count == 2

    table_profile = adapter.get_table_profile(
        source,
        "bakehouse.orders",
        sampling_limit=10,
        seed=5,
        stats_depth=StatsDepth.EXTENDED,
    )
    assert table_profile.comment == "Orders table"


def test_connect_prefers_explicit_source_host_http_path(monkeypatch) -> None:
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", "unused.json")
    connect_kwargs: dict[str, str] = {}

    def _fake_connect(**kwargs):
        connect_kwargs.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr(
        "src.adapters.databricks_adapter.load_databricks_credential",
        _mock_credential,
    )
    monkeypatch.setattr("src.adapters.databricks_adapter.sql.connect", _fake_connect)

    source = DataSource(
        name="dbx",
        ds_type="databricks",
        abs_path="databricks://samples.bakehouse",
        db="samples.bakehouse",
        cred_id="dbx_cred",
        host="dbc.override.example.com",
        http_path="/sql/1.0/warehouses/override",
        catalog="samples",
        schema="bakehouse",
    )

    DatabricksAdapter().discover_tables(source)

    assert connect_kwargs["server_hostname"] == "dbc.override.example.com"
    assert connect_kwargs["http_path"] == "/sql/1.0/warehouses/override"
    assert connect_kwargs["catalog"] == "samples"
    assert connect_kwargs["schema"] == "bakehouse"
