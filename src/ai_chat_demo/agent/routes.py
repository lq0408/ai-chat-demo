"""多 Agent 工作台 FastAPI 路由：融合 MCP Server、PostgresSaver、SSE 实时进度与 HITL 审批。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import json
import logging
import os
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ai_chat_demo.agent.context_manager import create_checkpointer
from ai_chat_demo.agent.graph import build_agent_graph
from ai_chat_demo.llm_client import Llmclient
from ai_chat_demo.mcp_bridge import McpStdioBridge
from ai_chat_demo.tools import execute_tool_function

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent", tags=["agent"])

_graph = None
_mcp_bridge: McpStdioBridge | None = None
_checkpointer: Any = None

READONLY_TOOL_NAMES = {"check_inventory", "get_order"}

# 节点名 -> 前端实时进度条展示文案
NODE_LABELS: dict[str, str] = {
    "supervisor": "总控路由决策完成",
    "rag_expert": "知识库检索与回答完成",
    "analysis_expert": "数据分析执行完成",
    "general_expert": "通用对话回复完成",
    "business_plan": "业务风控前置评估完成",
    "human_approval": "人工审批决策记录完成",
    "business_execute": "业务工具执行完成",
    "business_reject": "已取消高危业务操作",
    "parallel_subagents": "并行子 Agent 联合调查与汇总完成",
}


def _get_graph():
    """惰性初始化全局 LangGraph 实例；默认接入 MCP Server 动态发现并执行业务工具。"""
    global _graph, _mcp_bridge, _checkpointer
    if _graph is not None:
        return _graph

    _checkpointer = create_checkpointer()
    use_mcp = os.getenv("AGENT_USE_MCP", "true").strip().lower() in ("1", "true", "yes")

    tool_executor = execute_tool_function
    readonly_tools = None

    if use_mcp:
        try:
            bridge = McpStdioBridge.for_business_server()
            bridge.__enter__()
            _mcp_bridge = bridge
            tool_executor = bridge.execute_tool
            # 纵深防御：从 MCP 动态发现的工具里只筛出只读子集给非审批通道
            readonly_tools = [
                t for t in bridge.openai_tools
                if t["function"]["name"] in READONLY_TOOL_NAMES
            ]
            logger.info(
                "Multi-Agent 已接入 MCP Server，只读通道工具=%s",
                [t["function"]["name"] for t in readonly_tools],
            )
        except Exception as exc:
            logger.warning("启动 MCP Server 失败，自动降级为本地 tools.py: %s", exc)

    _graph = build_agent_graph(
        llm=Llmclient(),
        tool_executor=tool_executor,
        readonly_tools=readonly_tools,
        checkpointer=_checkpointer,
    )
    return _graph


def close_agent_resources() -> None:
    """FastAPI 停服时调用：优雅关闭 MCP 子进程与 PostgresSaver 连接池。"""
    global _graph, _mcp_bridge, _checkpointer
    if _mcp_bridge is not None:
        try:
            _mcp_bridge.__exit__(None, None, None)
        except Exception:
            logger.exception("关闭 MCP Bridge 异常")
        _mcp_bridge = None

    if _checkpointer is not None:
        conn = getattr(_checkpointer, "conn", None)
        if conn is not None and hasattr(conn, "close"):
            try:
                conn.close()
            except Exception:
                logger.exception("关闭 Checkpointer 连接池异常")
        _checkpointer = None

    _graph = None


class AgentRunRequest(BaseModel):
    message: str = Field(min_length=1, description="用户自然语言需求")
    thread_id: str | None = Field(default=None, description="会话线程 ID，留空则自动生成")
    dataset_id: str | None = Field(default=None, description="可选：数据分析数据集 ID")


class AgentResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1, description="暂停审批时返回的 thread_id")
    approved: bool = Field(description="true=批准执行，false=拒绝取消")
    comment: str = Field(default="", description="可选：审批备注")


class AgentGraphResponse(BaseModel):
    status: Literal["completed", "waiting_approval"]
    thread_id: str
    route: str = ""
    answer: str = ""
    pending_action: dict[str, Any] | None = None
    trace: list[dict[str, Any]] = Field(default_factory=list)


def _format_graph_output(thread_id: str, result: dict[str, Any]) -> AgentGraphResponse:
    """把 LangGraph invoke 返回值统一封装成前端友好的响应结构。"""
    interrupts = result.get("__interrupt__")
    if interrupts:
        first = interrupts[0]
        payload = getattr(first, "value", first)
        pending = payload.get("pending_action") if isinstance(payload, dict) else None
        msg = payload.get("message", "等待人工审批") if isinstance(payload, dict) else "等待人工审批"
        return AgentGraphResponse(
            status="waiting_approval",
            thread_id=thread_id,
            route=str(result.get("route", "business")),
            answer=msg,
            pending_action=pending,
            trace=list(result.get("trace", [])),
        )

    return AgentGraphResponse(
        status="completed",
        thread_id=thread_id,
        route=str(result.get("route", "")),
        answer=str(result.get("answer", "")),
        pending_action=None,
        trace=list(result.get("trace", [])),
    )


async def stream_graph_events(
    graph: Any,
    payload: dict[str, Any],
    thread_id: str,
) -> AsyncGenerator[dict[str, Any], None]:
    """将同步的 LangGraph.stream(stream_mode='updates') 桥接为非阻塞异步事件流。"""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    config = {"configurable": {"thread_id": thread_id}}

    def _worker() -> None:
        try:
            for chunk in graph.stream(payload, config, stream_mode="updates"):
                loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

    worker_future = loop.run_in_executor(None, _worker)

    yield {"type": "start", "thread_id": thread_id}

    route = ""
    answer = ""
    trace: list[dict[str, Any]] = []
    interrupted = False

    try:
        while True:
            kind, data = await queue.get()
            if kind == "done":
                break
            if kind == "error":
                logger.exception("流式 Agent 执行异常: %s", data)
                yield {"type": "error", "thread_id": thread_id, "message": f"Agent 执行失败: {data}"}
                return

            if not isinstance(data, dict):
                continue

            if "__interrupt__" in data:
                interrupted = True
                interrupts = data["__interrupt__"]
                first = interrupts[0] if interrupts else {}
                val = getattr(first, "value", first)
                pending = val.get("pending_action") if isinstance(val, dict) else None
                msg = val.get("message", "等待人工审批") if isinstance(val, dict) else "等待人工审批"
                yield {
                    "type": "interrupt",
                    "thread_id": thread_id,
                    "route": route or "business",
                    "message": msg,
                    "pending_action": pending,
                    "trace": trace,
                }
                continue

            for node_name, update in data.items():
                if not isinstance(update, dict):
                    continue
                if update.get("route"):
                    route = str(update["route"])
                if update.get("answer"):
                    answer = str(update["answer"])
                node_trace = update.get("trace") or []
                if isinstance(node_trace, list):
                    trace.extend(node_trace)

                label = NODE_LABELS.get(node_name, f"节点 {node_name} 完成")
                if node_name == "supervisor" and route:
                    label = f"{label}（分流至 {route}）"

                yield {
                    "type": "node_done",
                    "thread_id": thread_id,
                    "node": node_name,
                    "label": label,
                    "route": route,
                    "trace_item": node_trace[-1] if node_trace else {"node": node_name},
                }

        if not interrupted:
            yield {
                "type": "final",
                "thread_id": thread_id,
                "route": route,
                "answer": answer,
                "trace": trace,
            }
    finally:
        await worker_future


@router.post("/run", response_model=AgentGraphResponse)
async def run_agent(req: AgentRunRequest):
    """启动多 Agent 状态机（一次性返回完整结果）。"""
    thread_id = req.thread_id or uuid4().hex[:12]
    graph = await run_in_threadpool(_get_graph)
    config = {"configurable": {"thread_id": thread_id}}

    try:
        result = await run_in_threadpool(
            graph.invoke,
            {"user_input": req.message, "dataset_id": req.dataset_id},
            config,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent 执行失败: {exc}") from exc

    return _format_graph_output(thread_id, result)


@router.post("/run/stream")
async def run_agent_stream(req: AgentRunRequest):
    """启动多 Agent 状态机，通过 SSE 实时推送每个节点的进度、审批断点与最终结果。"""
    thread_id = req.thread_id or uuid4().hex[:12]
    graph = await run_in_threadpool(_get_graph)
    payload = {"user_input": req.message, "dataset_id": req.dataset_id}

    async def event_generator():
        async for event in stream_graph_events(graph, payload, thread_id):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/resume", response_model=AgentGraphResponse)
async def resume_agent(req: AgentResumeRequest):
    """提交人工审批决策，从断点恢复 LangGraph 状态机执行。"""
    graph = await run_in_threadpool(_get_graph)
    config = {"configurable": {"thread_id": req.thread_id}}

    try:
        result = await run_in_threadpool(
            graph.invoke,
            Command(resume={"approved": req.approved, "comment": req.comment}),
            config,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"恢复审批失败: {exc}") from exc

    return _format_graph_output(req.thread_id, result)