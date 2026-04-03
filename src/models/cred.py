from typing import NotRequired, TypedDict


class SnowflakeCred(TypedDict):
    account_id: str
    login: str
    password: str
    role: NotRequired[str]
    warehouse: NotRequired[str]


class DatabricksCred(TypedDict):
    server_hostname: str
    http_path: str
    access_token: str
