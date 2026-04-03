import json
import logging
from pathlib import Path

from src.models.cred import DatabricksCred

logger = logging.getLogger(__name__)


class DatabricksCredentialError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _validate_credential_payload(payload: object, cred_id: str) -> DatabricksCred:
    if not isinstance(payload, dict):
        raise DatabricksCredentialError(
            code="unknown_credential_id",
            message=f"Credential id not found: {cred_id}",
        )

    required_keys = ("server_hostname", "http_path", "access_token")
    for key in required_keys:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise DatabricksCredentialError(
                code="invalid_credential",
                message=(
                    "Databricks credential is missing required fields: "
                    "server_hostname, http_path, access_token"
                ),
            )

    return {
        "server_hostname": str(payload["server_hostname"]),
        "http_path": str(payload["http_path"]),
        "access_token": str(payload["access_token"]),
    }


def load_databricks_credential(cred_store_file: str, cred_id: str) -> DatabricksCred:
    logger.info("Loading Databricks credential", extra={"cred_id": cred_id})
    path = Path(cred_store_file)
    if not path.exists():
        raise DatabricksCredentialError(
            code="missing_credential_store",
            message=f"Credential store file does not exist: {cred_store_file}",
        )

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatabricksCredentialError(
            code="invalid_credential_store_json",
            message=f"Failed parsing credential store JSON: {exc}",
        ) from exc

    if not isinstance(payload, dict):
        raise DatabricksCredentialError(
            code="invalid_credential_store_shape",
            message="Credential store must contain a JSON object.",
        )

    return _validate_credential_payload(payload.get(cred_id), cred_id)
