import json

import pytest

from src.adapters.databricks_auth import (
    DatabricksCredentialError,
    load_databricks_credential,
)


def test_load_databricks_credential_success(tmp_path) -> None:
    cred_store = tmp_path / "cred_store.json"
    cred_store.write_text(
        json.dumps(
            {
                "dbx": {
                    "server_hostname": "dbc.example.com",
                    "http_path": "/sql/1.0/warehouses/abc",
                    "access_token": "token",
                }
            }
        ),
        encoding="utf-8",
    )

    credential = load_databricks_credential(str(cred_store), "dbx")

    assert credential["server_hostname"] == "dbc.example.com"
    assert credential["http_path"] == "/sql/1.0/warehouses/abc"
    assert credential["access_token"] == "token"


def test_load_databricks_credential_missing_store(tmp_path) -> None:
    with pytest.raises(DatabricksCredentialError) as exc_info:
        load_databricks_credential(str(tmp_path / "missing.json"), "dbx")

    assert exc_info.value.code == "missing_credential_store"


def test_load_databricks_credential_missing_required_fields(tmp_path) -> None:
    cred_store = tmp_path / "cred_store.json"
    cred_store.write_text(
        json.dumps({"dbx": {"server_hostname": "dbc.example.com"}}),
        encoding="utf-8",
    )

    with pytest.raises(DatabricksCredentialError) as exc_info:
        load_databricks_credential(str(cred_store), "dbx")

    assert exc_info.value.code == "invalid_credential"
