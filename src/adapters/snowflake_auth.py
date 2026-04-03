import json
import logging
from pathlib import Path

from src.models.cred import SnowflakeCred

logger = logging.getLogger(__name__)


class SnowflakeCredentialError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _validate_credential_payload(payload: object, cred_id: str) -> SnowflakeCred:
    if not isinstance(payload, dict):
        raise SnowflakeCredentialError(
            code="unknown_credential_id",
            message=f"Credential id not found: {cred_id}",
        )

    required_keys = ("account_id", "login", "password")
    for key in required_keys:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise SnowflakeCredentialError(
                code="invalid_credential",
                message=(
                    "Snowflake credential is missing required fields: "
                    "account_id, login, password"
                ),
            )

    validated: SnowflakeCred = {
        "account_id": str(payload["account_id"]),
        "login": str(payload["login"]),
        "password": str(payload["password"]),
    }

    role = payload.get("role")
    if isinstance(role, str) and role.strip():
        validated["role"] = role

    warehouse = payload.get("warehouse")
    if isinstance(warehouse, str) and warehouse.strip():
        validated["warehouse"] = warehouse

    return validated


def load_snowflake_credential(cred_store_file: str, cred_id: str) -> SnowflakeCred:
    logger.info("Loading Snowflake credential", extra={"cred_id": cred_id})
    path = Path(cred_store_file)
    if not path.exists():
        raise SnowflakeCredentialError(
            code="missing_credential_store",
            message=f"Credential store file does not exist: {cred_store_file}",
        )

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SnowflakeCredentialError(
            code="invalid_credential_store_json",
            message=f"Failed parsing credential store JSON: {exc}",
        ) from exc

    if not isinstance(payload, dict):
        raise SnowflakeCredentialError(
            code="invalid_credential_store_shape",
            message="Credential store must contain a JSON object.",
        )

    return _validate_credential_payload(payload.get(cred_id), cred_id)
