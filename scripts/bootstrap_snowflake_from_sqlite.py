import argparse
import json
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, cast

import snowflake.connector
from snowflake.connector import SnowflakeConnection

from src.models.cred import SnowflakeCred

SQLITE_TO_SNOWFLAKE_TYPE = {
    "INT": "NUMBER",
    "CHAR": "TEXT",
    "CLOB": "TEXT",
    "TEXT": "TEXT",
    "BLOB": "BINARY",
    "REAL": "FLOAT",
    "FLOA": "FLOAT",
    "DOUB": "FLOAT",
    "DEC": "NUMBER",
    "NUM": "NUMBER",
    "BOOL": "BOOLEAN",
    "DATE": "TIMESTAMP_NTZ",
    "TIME": "TIMESTAMP_NTZ",
}


def quote_identifier(name: str) -> str:
    return f'"{name.replace('"', '""')}"'


def chunks(
    rows: list[tuple[Any, ...]], chunk_size: int
) -> Iterator[list[tuple[Any, ...]]]:
    for index in range(0, len(rows), chunk_size):
        yield rows[index : index + chunk_size]


def normalize_sqlite_table_type(declared_type: str | None) -> str:
    if not declared_type:
        return "TEXT"
    upper = declared_type.upper()
    for pattern, mapped in SQLITE_TO_SNOWFLAKE_TYPE.items():
        if pattern in upper:
            return mapped
    return "TEXT"


def load_credential(cred_store_path: Path, cred_id: str) -> SnowflakeCred:
    payload = json.loads(cred_store_path.read_text(encoding="utf-8"))
    credential = payload.get(cred_id)
    if not isinstance(credential, dict):
        raise ValueError(f"Credential id not found in cred_store.json: {cred_id}")
    return cast(SnowflakeCred, credential)


def load_snowflake_cred_id_by_db(data_sources_path: Path) -> dict[str, str]:
    items = json.loads(data_sources_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("data_sources.json must contain a JSON array")

    cred_by_db: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("ds_type") != "snowflake":
            continue
        db = item.get("db")
        cred_id = item.get("cred_id")
        if isinstance(db, str) and isinstance(cred_id, str):
            cred_by_db[db] = cred_id
    return cred_by_db


def open_snowflake_connection(credential: SnowflakeCred) -> SnowflakeConnection:
    account = credential.get("account_id")
    user = credential.get("login")
    warehouse = credential.get("warehouse")
    role = credential.get("role")
    password = credential.get("password")

    if not isinstance(account, str) or not isinstance(user, str):
        raise ValueError("Credential must include account_id and login")
    if not isinstance(password, str) or not password.strip():
        raise ValueError("Credential must include a non-empty password for Snowflake")

    connect_kwargs: dict[str, Any] = {
        "account": account,
        "user": user,
        "password": password,
    }

    if isinstance(warehouse, str) and warehouse.strip():
        connect_kwargs["warehouse"] = warehouse
    if isinstance(role, str) and role.strip():
        connect_kwargs["role"] = role

    return snowflake.connector.connect(**connect_kwargs)


def sqlite_tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ).fetchall()
    return [str(row[0]) for row in rows]


def sqlite_table_schema(
    connection: sqlite3.Connection,
    table_name: str,
) -> list[dict[str, Any]]:
    safe_table_name = table_name.replace("'", "''")
    rows = connection.execute(f"PRAGMA table_info('{safe_table_name}')").fetchall()
    columns: list[dict[str, Any]] = []
    for row in rows:
        columns.append(
            {
                "name": str(row[1]),
                "declared_type": str(row[2]) if row[2] is not None else None,
                "not_null": bool(row[3]),
                "pk_order": int(row[5]),
            }
        )
    return columns


def create_snowflake_table_from_sqlite_schema(
    sf_connection: SnowflakeConnection,
    table_name: str,
    columns: list[dict[str, Any]],
) -> None:
    column_definitions: list[str] = []
    pk_columns: list[tuple[int, str]] = []

    for column in columns:
        quoted_name = quote_identifier(column["name"])
        sf_type = normalize_sqlite_table_type(column["declared_type"])
        nullable = "NOT NULL" if column["not_null"] else ""
        column_definitions.append(f"{quoted_name} {sf_type} {nullable}".strip())

        pk_order = column["pk_order"]
        if pk_order > 0:
            pk_columns.append((pk_order, column["name"]))

    if pk_columns:
        ordered_pk = [name for _, name in sorted(pk_columns, key=lambda item: item[0])]
        quoted_pk = ", ".join(quote_identifier(name) for name in ordered_pk)
        column_definitions.append(f"PRIMARY KEY ({quoted_pk})")

    ddl = (
        f"CREATE OR REPLACE TABLE {quote_identifier(table_name)} "
        f"({', '.join(column_definitions)})"
    )
    with sf_connection.cursor() as cursor:
        cursor.execute(ddl)


def copy_table_rows(
    sqlite_connection: sqlite3.Connection,
    sf_connection: SnowflakeConnection,
    table_name: str,
    column_names: Sequence[str],
    batch_size: int,
) -> int:
    quoted_columns = ", ".join(quote_identifier(name) for name in column_names)
    sqlite_rows = sqlite_connection.execute(
        f"SELECT {quoted_columns} FROM {quote_identifier(table_name)}"
    ).fetchall()

    if not sqlite_rows:
        return 0

    placeholders = ", ".join(["%s"] * len(column_names))
    insert_sql = (
        f"INSERT INTO {quote_identifier(table_name)} ({quoted_columns}) "
        f"VALUES ({placeholders})"
    )

    inserted = 0
    with sf_connection.cursor() as cursor:
        for batch in chunks([tuple(row) for row in sqlite_rows], batch_size):
            cursor.executemany(insert_sql, batch)
            inserted += len(batch)
    return inserted


def resolve_sqlite_db_name(target_db_name: str) -> str:
    return target_db_name


def migrate_sqlite_to_snowflake_database(
    sf_connection: SnowflakeConnection,
    data_dir: Path,
    target_db_name: str,
    sqlite_db_name: str,
    batch_size: int,
) -> None:
    sqlite_path = data_dir / f"{sqlite_db_name}.sqlite"
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")

    with sf_connection.cursor() as cursor:
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS {quote_identifier(target_db_name)}"
        )
        cursor.execute(f"USE DATABASE {quote_identifier(target_db_name)}")
        cursor.execute("CREATE SCHEMA IF NOT EXISTS PUBLIC")
        cursor.execute("USE SCHEMA PUBLIC")

    with sqlite3.connect(sqlite_path) as sqlite_connection:
        tables = sqlite_tables(sqlite_connection)
        print(
            f"Migrating {len(tables)} tables from {sqlite_path.name} "
            f"to Snowflake database {target_db_name}"
        )

        for table_name in tables:
            columns = sqlite_table_schema(sqlite_connection, table_name)
            create_snowflake_table_from_sqlite_schema(
                sf_connection, table_name, columns
            )
            column_names = [column["name"] for column in columns]
            row_count = copy_table_rows(
                sqlite_connection=sqlite_connection,
                sf_connection=sf_connection,
                table_name=table_name,
                column_names=column_names,
                batch_size=batch_size,
            )
            print(f"  - {table_name}: {row_count} rows")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create Snowflake databases and load tables/data from corresponding "
            "SQLite database files"
        )
    )
    parser.add_argument(
        "--cred-store",
        default="cred_store.json",
        help="Path to credential store JSON",
    )
    parser.add_argument(
        "--data-sources",
        default="data_sources.json",
        help="Path to data sources JSON",
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Directory containing source sqlite files",
    )
    parser.add_argument(
        "--databases",
        nargs="+",
        default=["gas_station", "crm_sales", "saklia"],
        help="Snowflake databases to create and load",
    )
    parser.add_argument(
        "--cred-id",
        default=None,
        help="Optional Snowflake credential id override",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Insert batch size for Snowflake executemany",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data_sources_path = Path(args.data_sources)
    cred_store_path = Path(args.cred_store)
    data_dir = Path(args.data_dir)

    if args.batch_size < 1:
        raise ValueError("--batch-size must be >= 1")

    cred_by_db = load_snowflake_cred_id_by_db(data_sources_path)
    default_cred_id = args.cred_id
    if default_cred_id is None:
        if "gas_station" in cred_by_db:
            default_cred_id = cred_by_db["gas_station"]
        elif cred_by_db:
            default_cred_id = next(iter(cred_by_db.values()))
        else:
            raise ValueError(
                "No Snowflake credential id found in data_sources.json; pass --cred-id"
            )

    assert default_cred_id is not None
    credential = load_credential(cred_store_path, default_cred_id)

    with open_snowflake_connection(credential) as sf_connection:
        for target_db_name in args.databases:
            sqlite_db_name = resolve_sqlite_db_name(target_db_name)
            migrate_sqlite_to_snowflake_database(
                sf_connection=sf_connection,
                data_dir=data_dir,
                target_db_name=target_db_name,
                sqlite_db_name=sqlite_db_name,
                batch_size=args.batch_size,
            )

    print("Snowflake migration completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
