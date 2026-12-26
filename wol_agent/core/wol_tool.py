import asyncio
import os
import socket

from models.device import Device

WOL_PACKETS = int(os.getenv("WOL_PACKETS", "3"))
WOL_INTERVAL = float(os.getenv("WOL_INTERVAL", "0.2"))


def format_magic_packet(
    mac: str,
) -> bytes:
    """
    根据网卡地址生成 WOL 魔术包
    :param mac: 目标网卡的 MAC 地址
    :return: 由 6 个同步字节和 16 份网卡地址组成的字节串
    """
    mac_bytes: bytes = bytes.fromhex(mac.replace(":", ""))
    if len(mac_bytes) != 6:
        raise ValueError("网卡地址无效")
    return b"\xff" * 6 + mac_bytes * 16


async def send_magic_packets(
    device: Device,
) -> None:
    """
    按配置的次数和间隔广播魔术包
    :param device: 包含 MAC 地址、广播地址和端口的设备信息
    """
    packet: bytes = format_magic_packet(mac=device["mac"])
    address: tuple[str, int] = (device["broadcast"], device["port"])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        for index in range(WOL_PACKETS):
            if index:
                await asyncio.sleep(WOL_INTERVAL)
            sock.sendto(packet, address)
