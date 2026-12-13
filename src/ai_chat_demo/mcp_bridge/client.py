"""MCP Client 桥接器：动态发现 MCP Server 工具，转换为 OpenAI Tool Schema 并同步执行。

设计亮点：
1. 在独立后台线程中用单个长生命周期协程 + AsyncExitStack 管理 stdio_client 和 ClientSession，
   彻底避免 AnyIO 跨 Task 退出 cancel scope 报错，且可直接被同步的 AgentRunner / LangGraph 调用。
2. 支持 allowed_tools 白名单，实现客户端侧的最小权限控制（例如只暴露只读工具）。
"""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
import json
import logging
import sys
import threading
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logger = logging.getLogger(__name__)


def mcp_tool_to_openai_schema(tool: Any) -> dict[str, Any]:
    """将 MCP Tool 对象转换为 OpenAI Function Calling 兼容的 Schema。"""
    input_schema = (
        getattr(tool, "input_schema", None)
        or getattr(tool, "inputSchema", None)
        or {"type": "object", "properties": {}}
    )
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": getattr(tool, "description", "") or "",
            "parameters": input_schema,
        },
    }


class McpStdioBridge:
    """面向同步 Agent 的 MCP stdio 桥接上下文管理器。

    用法：
        with McpStdioBridge.for_business_server() as bridge:
            runner = AgentRunner(llm, bridge.openai_tools, bridge.execute_tool)
            res = runner.run("查一下显示器库存")
    """

    def __init__(
        self,
        command: str,
        args: list[str],
        env: dict[str, str] | None = None,
        allowed_tools: set[str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._server_params = StdioServerParameters(
            command=command,
            args=args,
            env=env,
        )
        self._allowed_tools = set(allowed_tools) if allowed_tools is not None else None
        self._timeout = timeout

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: ClientSession | None = None
        self._shutdown_event: asyncio.Event | None = None
        self._ready_event = threading.Event()
        self._startup_error: BaseException | None = None

        self.raw_tools: list[Any] = []
        self.openai_tools: list[dict[str, Any]] = []

    @classmethod
    def for_business_server(
        cls,
        allowed_tools: set[str] | None = None,
        timeout: float = 30.0,
    ) -> McpStdioBridge:
        """快捷构造：使用当前虚拟环境的 Python 启动本地电商业务 MCP Server。"""
        return cls(
            command=sys.executable,
            args=["-m", "ai_chat_demo.mcp_bridge.business_server"],
            allowed_tools=allowed_tools,
            timeout=timeout,
        )

    def __enter__(self) -> McpStdioBridge:
        self._ready_event.clear()
        self._startup_error = None
        self._thread = threading.Thread(target=self._run_loop_thread, daemon=True)
        self._thread.start()

        if not self._ready_event.wait(timeout=self._timeout):
            raise TimeoutError(f"连接 MCP Server 超时（>{self._timeout}s）")
        if self._startup_error is not None:
            raise RuntimeError(f"启动 MCP Server 失败: {self._startup_error}") from self._startup_error
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._loop and self._shutdown_event:
            self._loop.call_soon_threadsafe(self._shutdown_event.set)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        self._session = None
        self._loop = None
        self._thread = None

    def _run_loop_thread(self) -> None:
        """在独立线程中运行 asyncio 事件循环，确保 enter/exit 在同一 Task 内完成。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._lifecycle_task())
        finally:
            loop.close()

    async def _lifecycle_task(self) -> None:
        self._shutdown_event = asyncio.Event()
        try:
            async with AsyncExitStack() as stack:
                read_stream, write_stream = await stack.enter_async_context(
                    stdio_client(self._server_params)
                )
                session = await stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()
                self._session = session

                # 启动时动态发现 MCP Server 暴露的所有工具
                listed = await session.list_tools()
                tools = list(listed.tools)
                if self._allowed_tools is not None:
                    tools = [t for t in tools if t.name in self._allowed_tools]

                self.raw_tools = tools
                self.openai_tools = [mcp_tool_to_openai_schema(t) for t in tools]
                logger.info(
                    "MCP Client 已就绪，动态发现 %d 个工具: %s",
                    len(self.openai_tools),
                    [t.name for t in self.raw_tools],
                )
                self._ready_event.set()

                # 挂起等待外部 __exit__ 发出关闭信号
                await self._shutdown_event.wait()
        except BaseException as exc:
            self._startup_error = exc
            self._ready_event.set()

    def execute_tool(self, tool_name: str, raw_args: str) -> dict[str, Any]:
        """兼容 AgentRunner 的同步 ToolExecutor 接口：(tool_name, raw_args_json) -> dict。"""
        if self._session is None or self._loop is None:
            return {"success": False, "error": "MCP Client 尚未连接，请使用 with 语句进入上下文"}

        if self._allowed_tools is not None and tool_name not in self._allowed_tools:
            return {
                "success": False,
                "error": f"权限拒绝：工具 {tool_name} 不在当前允许的白名单中",
            }

        try:
            params = json.loads(raw_args) if raw_args else {}
            if not isinstance(params, dict):
                return {"success": False, "error": "工具参数必须是合法 JSON 对象"}
        except json.JSONDecodeError as exc:
            return {"success": False, "error": f"参数 JSON 解析失败: {exc}"}

        try:
            future = asyncio.run_coroutine_threadsafe(
                self._session.call_tool(tool_name, params),
                self._loop,
            )
            result = future.result(timeout=self._timeout)
            return _parse_call_tool_result(result)
        except Exception as exc:
            logger.exception("调用 MCP 工具 %s 失败", tool_name)
            return {"success": False, "error": f"MCP 工具调用异常: {exc}"}

    def read_resource(self, uri: str) -> str:
        """读取 MCP Server 暴露的只读 Resource 文本内容。"""
        if self._session is None or self._loop is None:
            raise RuntimeError("MCP Client 尚未连接")
        future = asyncio.run_coroutine_threadsafe(
            self._session.read_resource(uri),
            self._loop,
        )
        result = future.result(timeout=self._timeout)
        texts = [getattr(item, "text", "") for item in result.contents if getattr(item, "text", None)]
        return "\n".join(texts)


def _parse_call_tool_result(result: Any) -> dict[str, Any]:
    """将 MCP CallToolResult 解包为项目统一的 {success, data/error} 字典。"""
    texts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text is not None:
            texts.append(text)

    combined = "\n".join(texts).strip()
    
    is_error = getattr(result, "is_error", None)
    if is_error is None:
        is_error = getattr(result, "isError", False)
    if is_error:
        return {"success": False, "error": combined or "MCP 工具返回错误"}

    if not combined:
        return {"success": True, "data": None}

    try:
        return {"success": True, "data": json.loads(combined)}
    except json.JSONDecodeError:
        return {"success": True, "data": combined}