from src.adapters.databricks_adapter import DatabricksAdapter
from src.adapters.factory import AdapterFactory


def test_factory_registers_databricks_aliases() -> None:
    factory = AdapterFactory()

    databricks_adapter = factory.get_adapter("databricks")
    databricks_sql_adapter = factory.get_adapter("databricks_sql")

    assert isinstance(databricks_adapter, DatabricksAdapter)
    assert isinstance(databricks_sql_adapter, DatabricksAdapter)
