import json

from src.data_sources import load_data_sources


def test_ingestion_keeps_valid_sources_and_reports_errors(
    tmp_path, monkeypatch
) -> None:
    valid_sqlite = tmp_path / "valid.db"
    valid_duckdb = tmp_path / "valid.duckdb"
    valid_sqlite.write_text("", encoding="utf-8")
    valid_duckdb.write_text("", encoding="utf-8")
    cred_store = tmp_path / "cred_store.json"
    cred_store.write_text(
        json.dumps(
            {
                "snow_ok": {
                    "account_id": "acct",
                    "login": "user",
                    "password": "secret",
                },
                "dbx_ok": {
                    "server_hostname": "dbc.example.com",
                    "http_path": "/sql/1.0/warehouses/abc",
                    "access_token": "token",
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", str(cred_store))

    sources_file = tmp_path / "sources.json"
    sources_file.write_text(
        json.dumps(
            [
                {"name": "sqlite_ok", "rel_path": "valid.db", "ds_type": "sqlite"},
                {"name": "duck_ok", "rel_path": "valid.duckdb", "ds_type": "duckdb"},
                {
                    "name": "snow_ok",
                    "ds_type": "snowflake",
                    "db": "analytics",
                    "cred_id": "snow_ok",
                },
                {
                    "name": "snow_missing_cred",
                    "ds_type": "snowflake",
                    "db": "analytics",
                },
                {
                    "name": "dbx_ok",
                    "ds_type": "databricks_sql",
                    "db": "samples.bakehouse",
                    "cred_id": "dbx_ok",
                },
                {
                    "name": "dbx_invalid_scope",
                    "ds_type": "databricks_sql",
                    "db": "samples",
                    "cred_id": "dbx_ok",
                },
                {
                    "name": "snow_bad_cred",
                    "ds_type": "snowflake",
                    "db": "analytics",
                    "cred_id": "missing_cred",
                },
                {"name": "bad_type", "rel_path": "x.db", "ds_type": "postgres"},
                {"name": "missing", "rel_path": "missing.db", "ds_type": "sqlite"},
            ]
        ),
        encoding="utf-8",
    )

    sources, errors = load_data_sources(str(sources_file), str(tmp_path))

    assert len(sources) == 4
    assert {source.name for source in sources} == {
        "sqlite_ok",
        "duck_ok",
        "snow_ok",
        "dbx_ok",
    }
    snow_source = next(source for source in sources if source.name == "snow_ok")
    assert snow_source.abs_path == "snowflake://analytics"
    assert snow_source.db == "analytics"
    assert snow_source.cred_id == "snow_ok"
    dbx_source = next(source for source in sources if source.name == "dbx_ok")
    assert dbx_source.ds_type == "databricks"
    assert dbx_source.abs_path == "databricks://samples.bakehouse"
    assert dbx_source.catalog == "samples"
    assert dbx_source.schema_name == "bakehouse"
    assert {error.code for error in errors} == {
        "invalid_snowflake_source",
        "invalid_databricks_source",
        "unknown_credential_id",
        "unsupported_source_type",
        "missing_source_file",
    }


def test_load_data_sources_prefers_explicit_cred_store_file_over_env(
    tmp_path, monkeypatch
) -> None:
    cred_store = tmp_path / "cred_store.json"
    cred_store.write_text(
        json.dumps(
            {
                "snow_ok": {
                    "account_id": "acct",
                    "login": "user",
                    "password": "secret",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PROFILER_CRED_STORE_FILE", str(tmp_path / "missing.json"))

    sources_file = tmp_path / "sources.json"
    sources_file.write_text(
        json.dumps(
            [
                {
                    "name": "snow_ok",
                    "ds_type": "snowflake",
                    "db": "analytics",
                    "cred_id": "snow_ok",
                }
            ]
        ),
        encoding="utf-8",
    )

    sources, errors = load_data_sources(
        str(sources_file),
        str(tmp_path),
        cred_store_file=str(cred_store),
    )

    assert len(sources) == 1
    assert sources[0].name == "snow_ok"
    assert errors == []
