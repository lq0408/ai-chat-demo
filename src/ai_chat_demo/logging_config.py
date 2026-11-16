"""统一的日志配置。

所有入口都从这里拿统一格式，输出到 stdout —— Docker / docker compose logs
直接可看，不落本地文件（12-factor：日志是事件流，文件由平台收集）。

日志级别用环境变量 LOG_LEVEL 覆盖，默认 INFO。
"""

import logging
import os
import sys

_CONFIGURED = False


def setup_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return

    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    root = logging.getLogger()
    root.handlers.clear()  # 避免 uvicorn / basicConfig 叠加出重复日志
    root.addHandler(handler)
    root.setLevel(level)
    # 第三方库的 INFO 太吵，只保留 WARNING 以上
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    _CONFIGURED = True