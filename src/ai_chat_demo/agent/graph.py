"""LangGraph 多 Agent 路由与人工审批（HITL）状态机（阶段 A2）。

核心能力：
1. Supervisor 意图路由：自动分发到 RAG 知识库 / 业务客服 / 数据分析 / 通用对话四个专家节点。
2. 防御性读写分离：只读业务查询直接走阶段 A1 的原生 AgentRunner；高危写操作（create_order）
   必须经过 human_approval 节点触发 LangGraph interrupt() 暂停，等待人工批准后从断点恢复。
3. 全链路依赖注入：支持离线零 API 费用单测。
"""

from __future__ import annotations

from collections.abc import Callable
import json
import logging
import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from ai_chat_demo.agent.runner import AgentConfig, AgentRunner
from ai_chat_demo.tools import TOOL_SCHEMAS, execute_tool_function
from concurrent.futures import ThreadPoolExecutor
import time
from ai_chat_demo.agent.subagent import SubagentOrchestrator, SubagentReport, SubagentSpec

logger = logging.getLogger(__name__)

RouteType = Literal["rag", "business", "analysis", "multi", "general"]

# 仅包含只读工具，确保不经过 HITL 审批的通道绝对无法偷跑 create_order（纵深防御）
READONLY_TOOL_SCHEMAS = [
    t for t in TOOL_SCHEMAS if t["function"]["name"] in {"check_inventory", "get_order"}
]

SUPERVISOR_SYSTEM_PROMPT = """你是一个企业 AI 总控路由器（Supervisor）。
请根据用户输入判断应该交由哪位专家处理，并严格只返回合法 JSON（不要 Markdown 代码块）：
{
  "route": "rag" | "business" | "analysis" | "multi" | "general",
  "reason": "一句简短的中文路由理由"
}

路由规则：
- "rag"：仅询问企业规章制度、产品说明、文档知识、退换货政策等知识库问题。
- "business"：仅查询商品库存、查询订单状态、创建订单/下单购买等实时业务操作。
- "analysis"：对已上传的 CSV/Excel 数据集做统计、分组汇总、趋势分析、排名计算。
- "multi"：同时横跨多个领域的复合问题（例如既要查实时库存/订单，又要查企业制度/退换货政策），需要多个子 Agent 并行联合调查。
- "general"：普通打招呼、闲聊或不属于以上类别的问题。
"""

BUSINESS_PLAN_SYSTEM_PROMPT = """你是电商业务风控前置规划器。
判断用户请求是否要执行**高危写操作（create_order 下单扣库存）**，严格只返回合法 JSON（不要 Markdown 代码块）：

如果用户明确要求下单/购买某商品：
{
  "needs_approval": true,
  "action": "create_order",
  "product_name": "商品名称",
  "quantity": 1,
  "reason": "创建订单将直接扣减库存，需人工审批确认"
}

如果只是查询库存、查询订单等只读操作：
{
  "needs_approval": false,
  "action": "readonly_query",
  "reason": "只读查询，无需审批"
}
"""
MULTI_PLANNER_PROMPT = """你是多 Agent 任务拆解规划器。
请把用户的复合问题拆解为 1 到 4 个彼此独立、可并行执行的子任务，严格只返回合法 JSON（不要 Markdown 代码块）：
{
  "subtasks": [
    {"agent": "business_scout" | "knowledge_scout" | "general_scout", "task": "清晰具体的单一子任务指令"}
  ]
}

可用子 Agent 能力：
- "business_scout"：只读业务巡检（查询指定商品库存、查询指定订单状态）。如果涉及多个商品或多个订单，可拆成多个并行的 business_scout 任务。
- "knowledge_scout"：企业知识库检索（查询制度、退换货政策、产品手册、售后条款等）。
- "general_scout"：通用分析/对比/计算（不依赖外部库，适合做规则解释或通用推理）。
"""

class AgentState(TypedDict, total=False):
    """LangGraph 共享状态字典。"""

    # 输入参数
    user_input: str
    dataset_id: str | None

    # Supervisor 路由结果
    route: RouteType
    route_reason: str

    # 业务风控与 HITL 审批状态
    pending_action: dict[str, Any] | None
    approved: bool | None
    approval_comment: str

    # 最终输出与可观测轨迹（operator.add 让每个节点只需返回增量列表，LangGraph 自动追加）
    answer: str
    trace: Annotated[list[dict[str, Any]], operator.add]


def build_agent_graph(
    llm: Any,
    rag_fn: Callable[[str], dict[str, Any]] | None = None,
    analysis_fn: Callable[[str, str], dict[str, Any]] | None = None,
    tool_executor: Callable[[str, str], dict[str, Any]] = execute_tool_function,
    checkpointer: Any = None,
    readonly_tools: list[dict[str, Any]] | None = None,
):
    """构建并编译多 Agent + HITL 状态图。

    Args:
        llm: 模型客户端（生产传 Llmclient 实例，单测可传 FakeLLM）。
        rag_fn: 知识库问答函数 (question) -> {"answer": str, "sources": list}。
        analysis_fn: 数据分析函数 (dataset_id, question) -> {"success": bool, "report": str, "error": str}。
        tool_executor: 业务工具执行器，默认使用 ai_chat_demo.tools.execute_tool_function。
        checkpointer: LangGraph 断点持久化器，默认 MemorySaver（生产可替换为 PostgresSaver）。
    """

    def supervisor_node(state: AgentState) -> dict[str, Any]:
        user_input = state["user_input"]
        dataset_id = state.get("dataset_id")

        # 强信号优先：用户显式指定了 dataset_id 时，直接路由到数据分析专家
        if dataset_id:
            return {
                "route": "analysis",
                "route_reason": f"检测到已绑定数据集 {dataset_id}，直达数据分析专家",
                "trace": [
                    {
                        "node": "supervisor",
                        "route": "analysis",
                        "reason": f"已指定 dataset_id={dataset_id}",
                    }
                ],
            }

        raw = llm.chat_normal(
            [
                {"role": "system", "content": SUPERVISOR_SYSTEM_PROMPT},
                {"role": "user", "content": user_input},
            ]
        )
        parsed = _extract_json_dict(raw)
        route = parsed.get("route", "general")
        if route not in ("rag", "business", "analysis","multi", "general"):
            route = "general"
        reason = str(parsed.get("reason") or "默认路由")

        logger.info("Supervisor 路由结果: route=%s reason=%s", route, reason)
        return {
            "route": route,
            "route_reason": reason,
            "trace": [{"node": "supervisor", "route": route, "reason": reason}],
        }

    def rag_expert_node(state: AgentState) -> dict[str, Any]:
        question = state["user_input"]
        handler = rag_fn or _default_rag_fn
        try:
            res = handler(question)
            answer = res.get("answer", "知识库未返回内容")
            sources = res.get("sources", [])
            return {
                "answer": answer,
                "trace": [
                    {
                        "node": "rag_expert",
                        "sources_count": len(sources),
                        "success": True,
                    }
                ],
            }
        except Exception as exc:
            logger.exception("RAG 专家执行失败")
            return {
                "answer": f"知识库查询失败：{exc}",
                "trace": [{"node": "rag_expert", "success": False, "error": str(exc)}],
            }

    def analysis_expert_node(state: AgentState) -> dict[str, Any]:
        dataset_id = state.get("dataset_id")
        if not dataset_id:
            return {
                "answer": "数据分析需要先上传 CSV/Excel 文件获取 dataset_id，请先在「数据分析」页面上传后再提问。",
                "trace": [
                    {"node": "analysis_expert", "success": False, "error": "缺少 dataset_id"}
                ],
            }
        handler = analysis_fn or _default_analysis_fn
        try:
            res = handler(dataset_id, state["user_input"])
            if not res.get("success"):
                err = res.get("error", "分析执行失败")
                return {
                    "answer": f"数据分析未能完成：{err}",
                    "trace": [{"node": "analysis_expert", "success": False, "error": err}],
                }
            return {
                "answer": res.get("report", ""),
                "trace": [{"node": "analysis_expert", "success": True, "dataset_id": dataset_id}],
            }
        except Exception as exc:
            logger.exception("数据分析专家执行失败")
            return {
                "answer": f"数据分析异常：{exc}",
                "trace": [{"node": "analysis_expert", "success": False, "error": str(exc)}],
            }

    def general_expert_node(state: AgentState) -> dict[str, Any]:
        reply = llm.chat_normal(
            [
                {
                    "role": "system",
                    "content": "你是一个友好、简洁的企业 AI 助理。你可以协助用户查知识库、查库存/下单、分析表格数据。",
                },
                {"role": "user", "content": state["user_input"]},
            ]
        )
        return {
            "answer": reply,
            "trace": [{"node": "general_expert", "success": True}],
        }

    def business_plan_node(state: AgentState) -> dict[str, Any]:
        """识别业务请求是否为高危写操作（create_order）。"""
        raw = llm.chat_normal(
            [
                {"role": "system", "content": BUSINESS_PLAN_SYSTEM_PROMPT},
                {"role": "user", "content": state["user_input"]},
            ]
        )
        parsed = _extract_json_dict(raw)
        needs_approval = bool(parsed.get("needs_approval"))

        if needs_approval and parsed.get("action") == "create_order":
            product_name = str(parsed.get("product_name") or "").strip()
            if product_name:
                try:
                    quantity = int(parsed.get("quantity") or 1)
                except (TypeError, ValueError):
                    quantity = 1
                pending = {
                    "action": "create_order",
                    "product_name": product_name,
                    "quantity": max(1, quantity),
                    "reason": str(parsed.get("reason") or "下单将扣减库存，需人工确认"),
                }
                return {
                    "pending_action": pending,
                    "trace": [
                        {
                            "node": "business_plan",
                            "needs_approval": True,
                            "pending_action": pending,
                        }
                    ],
                }

        return {
            "pending_action": None,
            "trace": [{"node": "business_plan", "needs_approval": False}],
        }

    def human_approval_node(state: AgentState) -> dict[str, Any]:
        """HITL 人工审批节点：调用 interrupt() 冻结图状态，等待人工决策。

        注意：LangGraph 恢复执行时会从本节点第一行重新运行，因此 interrupt() 之前
        严禁放置任何数据库写入或外部副作用操作！
        """
        pending = state.get("pending_action") or {}
        decision = interrupt(
            {
                "type": "approval_required",
                "message": "检测到高危写操作（创建订单并扣减库存），请确认是否批准执行。",
                "pending_action": pending,
            }
        )
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        comment = str(decision.get("comment", "")) if isinstance(decision, dict) else ""

        return {
            "approved": approved,
            "approval_comment": comment,
            "trace": [
                {
                    "node": "human_approval",
                    "approved": approved,
                    "comment": comment,
                }
            ],
        }

    def business_execute_node(state: AgentState) -> dict[str, Any]:
        """执行业务操作：已批准的下单直接落库；只读查询复用 A1 原生 AgentRunner。"""
        pending = state.get("pending_action")

        # 分支 1：人工已批准高危下单
        if pending and pending.get("action") == "create_order":
            args_json = json.dumps(
                {
                    "product_name": pending["product_name"],
                    "quantity": pending["quantity"],
                },
                ensure_ascii=False,
            )
            res = tool_executor("create_order", args_json)
            if res.get("success"):
                data = res.get("data", {})
                if isinstance(data, dict) and data.get("ok") is False:
                    msg = f"审批已通过，但下单失败：{data.get('error', '未知业务错误')}"
                else:
                    msg = (
                        f"人工审批已通过，下单成功！\n"
                        f"- 商品：{pending['product_name']}\n"
                        f"- 数量：{pending['quantity']}\n"
                        f"- 执行结果：{json.dumps(data, ensure_ascii=False)}"
                    )
            else:
                msg = f"审批已通过，但工具执行失败：{res.get('error', '未知错误')}"

            return {
                "answer": msg,
                "trace": [
                    {
                        "node": "business_execute",
                        "mode": "approved_write",
                        "tool": "create_order",
                        "result": res,
                    }
                ],
            }

        # 分支 2：只读查询 -> 复用阶段 A1 的 AgentRunner（且只注入只读工具集）
        runner = AgentRunner(
            llm=llm,
            tools=readonly_tools if readonly_tools is not None else READONLY_TOOL_SCHEMAS,
            tool_executor=tool_executor,
            system_prompt=(
                "你是电商只读查询客服，只能使用 check_inventory 和 get_order 查询真实库存或订单。"
                "严禁编造数据。"
            ),
            config=AgentConfig(max_steps=4, temperature=0.2),
        )
        run_res = runner.run(state["user_input"])
        return {
            "answer": run_res.answer,
            "trace": [
                {
                    "node": "business_execute",
                    "mode": "readonly_react",
                    "stop_reason": run_res.stop_reason,
                    "steps_count": len(run_res.steps),
                    "total_tokens": run_res.total_tokens,
                }
            ],
        }

    def business_reject_node(state: AgentState) -> dict[str, Any]:
        """人工拒绝高危操作后的安全收口节点。"""
        pending = state.get("pending_action") or {}
        comment = state.get("approval_comment", "").strip()
        suffix = f"（审批备注：{comment}）" if comment else ""
        return {
            "answer": (
                f"已根据人工审批意见取消操作：未执行「{pending.get('action', 'create_order')}」"
                f"（商品：{pending.get('product_name', '-')}，数量：{pending.get('quantity', '-')}）{suffix}。"
            ),
            "trace": [{"node": "business_reject", "cancelled": True}],
        }

    def parallel_subagents_node(state: AgentState) -> dict[str, Any]:
        """通用并行子 Agent 节点：LLM 动态拆解子任务 -> 按花名册匹配 -> run_parallel 并发 -> synthesize 汇总。"""
        question = state["user_input"]
        orch = SubagentOrchestrator(llm=llm, max_workers=4)
        rag_handler = rag_fn or _default_rag_fn

        # 把知识库检索也封装成标准 Tool，这样所有专家都能统一做成 SubagentSpec！
        rag_tool_schema = [
            {
                "type": "function",
                "function": {
                    "name": "search_knowledge_base",
                    "description": "检索企业知识库文档并回答制度、产品说明、售后政策等问题",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "要检索的问题关键词"}
                        },
                        "required": ["query"],
                    },
                },
            }
        ]

        def _rag_tool_executor(name: str, raw_args: str) -> dict[str, Any]:
            if name != "search_knowledge_base":
                return {"success": False, "error": f"未知工具 {name}"}
            try:
                params = json.loads(raw_args) if raw_args else {}
                query = str(params.get("query") or question)
                return {"success": True, "data": rag_handler(query)}
            except Exception as exc:
                return {"success": False, "error": f"知识库查询失败: {exc}"}

        # 通用子 Agent 花名册（以后加新能力只需在这里多注册 1 项）
        registry: dict[str, SubagentSpec] = {
            "business_scout": SubagentSpec(
                name="business_scout",
                system_prompt="你是只读业务巡检子 Agent，调用工具获取真实库存或订单后，用 100 字以内给出事实结论。",
                tools=readonly_tools if readonly_tools is not None else READONLY_TOOL_SCHEMAS,
                tool_executor=tool_executor,
                max_steps=4,
                max_total_tokens=6000,
            ),
            "knowledge_scout": SubagentSpec(
                name="knowledge_scout",
                system_prompt="你是企业知识库检索子 Agent，请调用 search_knowledge_base 获取文档依据后，用 120 字以内给出准确结论。",
                tools=rag_tool_schema,
                tool_executor=_rag_tool_executor,
                max_steps=3,
                max_total_tokens=6000,
            ),
            "general_scout": SubagentSpec(
                name="general_scout",
                system_prompt="你是通用分析子 Agent，请针对委派的子问题直接给出简洁、条理清晰的结论（150 字以内）。",
                tools=[],
                max_steps=2,
                max_total_tokens=4000,
            ),
        }

        # 第 1 步：Planner 动态拆解用户的任意复合问题
        plan_raw = llm.chat_normal(
            [
                {"role": "system", "content": MULTI_PLANNER_PROMPT},
                {"role": "user", "content": question},
            ]
        )
        plan_data = _extract_json_dict(plan_raw)
        raw_subtasks = plan_data.get("subtasks") if isinstance(plan_data.get("subtasks"), list) else []

        assignments: list[tuple[SubagentSpec, str]] = []
        for item in raw_subtasks[:4]:
            if not isinstance(item, dict):
                continue
            agent_key = str(item.get("agent") or "general_scout")
            sub_task = str(item.get("task") or "").strip()
            if agent_key in registry and sub_task:
                assignments.append((registry[agent_key], sub_task))

        # 兜底：若 Planner 没拆出有效子任务，至少交给 general_scout 处理
        if not assignments:
            assignments = [(registry["general_scout"], question)]

        # 第 2 步：真正调用 SubagentOrchestrator.run_parallel() 并行隔离执行
        reports = orch.run_parallel(assignments)

        # 第 3 步：主 Agent 拿着各子 Agent 的精炼战报汇总输出（静态前缀命中 Prompt Caching）
        final_answer = orch.synthesize(question, reports)
        return {
            "answer": final_answer,
            "trace": [
                {
                    "node": "parallel_subagents",
                    "planned_count": len(assignments),
                    "subagents": [
                        {
                            "name": r.name,
                            "task": r.task,
                            "stop_reason": r.stop_reason,
                            "steps_used": r.steps_used,
                            "isolated_tokens": r.isolated_tokens,
                            "latency_ms": r.latency_ms,
                        }
                        for r in reports
                    ],
                }
            ],
        }   

    # ---- 条件路由函数 ----
    def route_after_supervisor(state: AgentState) -> str:
        mapping = {
            "rag": "rag_expert",
            "business": "business_plan",
            "analysis": "analysis_expert",
            "multi": "parallel_subagents",
            "general": "general_expert",
        }
        return mapping.get(state.get("route", "general"), "general_expert")

    def route_after_business_plan(state: AgentState) -> str:
        return "human_approval" if state.get("pending_action") else "business_execute"

    def route_after_approval(state: AgentState) -> str:
        return "business_execute" if state.get("approved") else "business_reject"

    # ---- 装配 StateGraph ----
    builder = StateGraph(AgentState)
    builder.add_node("supervisor", supervisor_node)
    builder.add_node("rag_expert", rag_expert_node)
    builder.add_node("analysis_expert", analysis_expert_node)
    builder.add_node("general_expert", general_expert_node)
    builder.add_node("business_plan", business_plan_node)
    builder.add_node("human_approval", human_approval_node)
    builder.add_node("business_execute", business_execute_node)
    builder.add_node("business_reject", business_reject_node)
    builder.add_node("parallel_subagents",parallel_subagents_node)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_after_supervisor,
        {
            "rag_expert": "rag_expert",
            "business_plan": "business_plan",
            "analysis_expert": "analysis_expert",
            "general_expert": "general_expert",
            "parallel_subagents": "parallel_subagents",
        },
    )
    builder.add_edge("rag_expert", END)
    builder.add_edge("analysis_expert", END)
    builder.add_edge("general_expert", END)

    builder.add_conditional_edges(
        "business_plan",
        route_after_business_plan,
        {
            "human_approval": "human_approval",
            "business_execute": "business_execute",
        },
    )
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {
            "business_execute": "business_execute",
            "business_reject": "business_reject",
        },
    )
    builder.add_edge("business_execute", END)
    builder.add_edge("business_reject", END)
    builder.add_edge("parallel_subagents", END)

    return builder.compile(checkpointer=checkpointer or MemorySaver())


def _extract_json_dict(text: str) -> dict[str, Any]:
    """容错提取模型返回的 JSON 对象（兼容带 ```json 包裹的情况）。"""
    cleaned = (text or "").strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in cleaned:
        cleaned = cleaned.split("```", 1)[1].split("```", 1)[0].strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _default_rag_fn(question: str) -> dict[str, Any]:
    """默认复用 pgvector 知识库问答服务。"""
    from ai_chat_demo.pg_service import get_or_create_demo_user, rag_answer_pgvector

    user = get_or_create_demo_user()
    return rag_answer_pgvector(query=question, top_k=5, user_id=user["user_id"])


def _default_analysis_fn(dataset_id: str, question: str) -> dict[str, Any]:
    """默认复用数据分析模块已上传的数据集与执行器。"""
    from ai_chat_demo.analysis.executor import execute
    from ai_chat_demo.analysis.report import generate_report
    from ai_chat_demo.analysis.routes import _DATASETS, _llm

    dataset = _DATASETS.get(dataset_id)
    if dataset is None:
        return {"success": False, "error": f"数据集 {dataset_id} 不存在，请先上传"}
    exec_res = execute(question, dataset["profile"], dataset["df"], _llm)
    if not exec_res["success"]:
        return {"success": False, "error": exec_res["error"]}
    report = generate_report(
        question, dataset["profile"], exec_res["code"], exec_res["result_text"], _llm
    )
    return {"success": True, "report": report}