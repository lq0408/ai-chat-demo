"""多 Agent 工作台 FastAPI 路由：支持启动任务与 HITL 人工审批恢复。"""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from langgraph.types import Command
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ai_chat_demo.agent.graph import build_agent_graph
from ai_chat_demo.llm_client import Llmclient
from ai_chat_demo.agent.context_manager import create_checkpointer

router = APIRouter(prefix="/api/agent", tags=["agent"])

_graph = None


def _get_graph():
    """惰性初始化全局编译好的 LangGraph 实例（共享同一份 Checkpointer）。"""
    global _graph
    if _graph is None:
        _graph = build_agent_graph(llm=Llmclient(), checkpointer=create_checkpointer())
    return _graph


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


@router.post("/run", response_model=AgentGraphResponse)
async def run_agent(req: AgentRunRequest):
    """启动多 Agent 状态机；如遇高危操作将返回 waiting_approval 与 thread_id。"""
    thread_id = req.thread_id or uuid4().hex[:12]
    graph = _get_graph()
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


@router.post("/resume", response_model=AgentGraphResponse)
async def resume_agent(req: AgentResumeRequest):
    """提交人工审批决策，从断点恢复 LangGraph 状态机执行。"""
    graph = _get_graph()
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