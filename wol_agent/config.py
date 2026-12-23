import os
from urllib.parse import urlsplit

URL = os.getenv("WORKER_URL", "").rstrip("/")
TOKEN = os.getenv("TOKEN")
PROXY = os.getenv("proxy", "").strip() or None
LIMIT = int(os.getenv("MAX_CONCURRENCY", "20"))
PING = float(os.getenv("PING_TIMEOUT", "1"))
INTERVAL = float(os.getenv("PING_INTERVAL", ".2"))
DEVICE_TIMEOUT = float(os.getenv("DEVICE_TIMEOUT", "10"))
PACKETS = int(os.getenv("WOL_PACKETS", "3"))
GAP = float(os.getenv("WOL_INTERVAL", ".2"))
POLL = float(os.getenv("POLL_INTERVAL", "5"))
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "10"))


def validate():
    origin = urlsplit(URL)
    if origin.scheme != "https" or not origin.hostname or origin.path or origin.query or origin.fragment or origin.username or not TOKEN:
        raise ValueError("请配置 HTTPS 地址 WORKER_URL 和共享密钥 TOKEN")
    if min(LIMIT, PING, DEVICE_TIMEOUT, PACKETS, POLL, HTTP_TIMEOUT) <= 0 or min(GAP, INTERVAL) < 0:
        raise ValueError("轮询参数无效")
