"""兼容现有 Docker 和命令行启动方式。"""

import asyncio

from tasks.run_wol_agent import main


if __name__ == "__main__":
    asyncio.run(main())
