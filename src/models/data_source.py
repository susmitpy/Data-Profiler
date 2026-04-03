from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RawDataSource(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    rel_path: str | None = None
    ds_type: str
    db: str | None = None
    cred_id: str | None = None
    host: str | None = None
    http_path: str | None = None
    catalog: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")


class DataSource(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    rel_path: str | None = None
    ds_type: Literal["sqlite", "duckdb", "snowflake", "databricks"]
    abs_path: str
    db: str | None = None
    cred_id: str | None = None
    host: str | None = None
    http_path: str | None = None
    catalog: str | None = None
    schema_name: str | None = Field(default=None, alias="schema")

    @property
    def identity_key(self) -> str:
        return f"{self.ds_type}:{self.name}"
