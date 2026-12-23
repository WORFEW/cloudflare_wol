from typing import Literal, NotRequired, TypedDict


class PingResult(TypedDict):
    device_id: str
    status: Literal["online", "offline", "unknown"]
    ping_attempts: int
    ping_success: bool | None
    error: NotRequired[str]
