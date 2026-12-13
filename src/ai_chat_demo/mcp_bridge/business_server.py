"""标准 MCP Server：把电商库存与订单业务封装为可插拔的 MCP Tools & Resources。

运行方式：
    uv run python -m ai_chat_demo.mcp_bridge.business_server

重要约束：
    stdio 传输模式下，stdout 严格专用于 JSON-RPC 协议帧，
    所有日志必须输出到 stderr，严禁在本文件或下游调用中使用 print()！
"""

from __future__ import annotations

import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer

from ai_chat_demo.database import (
    check_inventory as db_check_inventory,
    create_order as db_create_order,
    get_connection,
    get_order as db_get_order,
    init_db,
)

# 强制将日志导向 stderr，防止污染 stdio 的 JSON-RPC 通道
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ai_chat_demo.mcp_business_server")

# 初始化数据库表与默认商品数据
init_db()

# 创建标准 FastMCP 实例
mcp = MCPServer("ai-chat-business")


@mcp.tool()
def check_inventory(product_name: str) -> dict[str, Any]:
    """按商品名称查询当前实时库存数量（只读操作）。

    Args:
        product_name: 商品名称，例如：显示器、键盘、鼠标、笔记本电脑
    """
    logger.info("MCP Tool check_inventory: product_name=%s", product_name)
    return db_check_inventory(product_name)


@mcp.tool()
def get_order(order_id: int) -> dict[str, Any]:
    """根据订单 ID 查询订单详情（只读操作）。

    Args:
        order_id: 订单编号（正整数）
    """
    logger.info("MCP Tool get_order: order_id=%s", order_id)
    return db_get_order(order_id)


@mcp.tool()
def create_order(product_name: str, quantity: int) -> dict[str, Any]:
    """创建订单并扣减库存（高危写操作，数量超过库存时会失败）。

    Args:
        product_name: 商品名称
        quantity: 购买数量（正整数）
    """
    logger.info("MCP Tool create_order: product_name=%s quantity=%s", product_name, quantity)
    return db_create_order(product_name, quantity)


@mcp.resource("business://catalog")
def get_catalog() -> str:
    """只读资源：返回当前所有在售商品及库存概览。"""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT product_id, name, stock FROM products ORDER BY product_id ASC"
        ).fetchall()
    lines = ["当前在售商品目录："]
    for row in rows:
        lines.append(f"- #{row['product_id']} {row['name']}（库存：{row['stock']}）")
    return "\n".join(lines)


def main() -> None:
    """以 stdio 模式启动 MCP Server（也可在需要远程部署时改为 streamable-http）。"""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()