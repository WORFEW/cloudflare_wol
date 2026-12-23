import asyncio
import socket
from config import PACKETS, GAP
from models.device import Device

def magic(mac):
    raw = bytes.fromhex(mac.replace(":", ""))
    if len(raw) != 6:
        raise ValueError("网卡地址无效")
    return b"\xff" * 6 + raw * 16


async def send(d: Device):
    packet = magic(d["mac"])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        for i in range(PACKETS):
            if i:
                await asyncio.sleep(GAP)
            sock.sendto(packet, (d["broadcast"], d["port"]))
