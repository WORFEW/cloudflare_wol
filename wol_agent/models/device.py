from typing import TypedDict


class Device(TypedDict):
    device_id: str
    name: str
    ip: str
    mac: str
    broadcast: str
    port: int
