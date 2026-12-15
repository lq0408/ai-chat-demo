"""上下文工程模块（v2.1）：Token 估算、工具大输出裁剪、安全边界滚动压缩与 Checkpointer 工厂。"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

SUMMARY_PREFIX = "【历史对话压缩摘要（由系统自动生成，保留关键事实与约束）】\n"

COMPACT_SYSTEM_PROMPT = """你是 AI Agent 上下文压缩引擎。
请把给定的历史对话（可能包含之前的摘要、工具调用记录）压缩为一份**高密度、结构化中文摘要**，严格按以下 4 块输出（总字数控制在 300 字以内）：

1. 用户核心目标：用户最终要解决什么问题。
2. 已确认的关键事实与参数：商品名、订单号、数据结论、用户明确提出过的约束条件（如预算、地区、格式要求）。
3. 已完成的工具操作与结果：调过哪些工具、成功或失败的关键结论（禁止编造未出现的数据）。
4. 待办与未决事项：下一步还需要做什么。
"""


class CompactionConfig(BaseModel):
    """上下文压缩与裁剪配置。"""

    max_context_tokens: int = Field(
        default=6000, ge=500, description="触发滚动压缩的估算 Token 阈值"
    )
    keep_recent_messages: int = Field(
        default=4, ge=2, le=20, description="压缩后至少保留的近期原始消息条数"
    )
    max_tool_output_chars: int = Field(
        default=2000, ge=200, description="单条工具输出允许进入上下文的最大字符数"
    )


class CompactionStats(BaseModel):
    """记录一次压缩检查的可观测指标。"""

    triggered: bool = False
    tokens_before: int = 0
    tokens_after: int = 0
    messages_before: int = 0
    messages_after: int = 0
    compressed_count: int = 0


def estimate_text_tokens(text: str) -> int:
    """轻量中英文混合 Token 估算（无需加载重型分词器）。

    经验值：中文字符约 1.5 字 ≈ 1 token，ASCII 英文/数字/JSON 约 4 字符 ≈ 1 token。
    """
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    ascii_chars = len(text) - non_ascii
    return max(1, int(non_ascii / 1.5 + ascii_chars / 4.0))


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    """估算整个 messages 列表的 Token 占用（含 tool_calls 与结构开销）。"""
    total = 0
    for msg in messages:
        total += 4  # 每条消息的 role / 边界固定开销
        content = msg.get("content")
        if isinstance(content, str):
            total += estimate_text_tokens(content)
        elif content is not None:
            total += estimate_text_tokens(json.dumps(content, ensure_ascii=False))
        tool_calls = msg.get("tool_calls")
        if tool_calls:
            total += estimate_text_tokens(json.dumps(tool_calls, ensure_ascii=False))
    return total


def truncate_tool_output(raw_text: str, max_chars: int = 2000) -> str:
    """工具大输出裁剪：防止单次查出超大表格/日志直接撑爆上下文。

    保留头部 70%（字段名与前几条记录）+ 尾部 20%（汇总/报错尾行），中间用截断提示替代。
    """
    if len(raw_text) <= max_chars:
        return raw_text

    head_len = int(max_chars * 0.7)
    tail_len = int(max_chars * 0.2)
    omitted = len(raw_text) - head_len - tail_len
    return (
        f"{raw_text[:head_len]}\n"
        f"... [已裁剪 {omitted} 字符以保护上下文预算，原文共 {len(raw_text)} 字符] ...\n"
        f"{raw_text[-tail_len:]}"
    )


def _find_safe_split_index(body: list[dict[str, Any]], keep_recent: int) -> int:
    """在不含 system 的消息列表 body 中寻找安全的切分点 split_idx。

    body[:split_idx] 将被压缩为摘要，body[split_idx:] 将原样保留。

    核心不变量（严防 400 报错）：
    OpenAI / Qwen 协议要求每条 role='tool' 消息前面必须紧邻对应的 assistant(tool_calls)。
    因此保留段 body[split_idx:] 绝对不能以 role='tool' 开头！
    如果默认切分点正好落在 tool 消息上，则向左回退，把发起这次调用的 assistant(tool_calls)
    一并划入保留段，确保整组工具调用原子完整。
    """
    n = len(body)
    if n <= keep_recent:
        return 0

    split_idx = n - keep_recent

    # 如果切分点落在 tool 消息上，向左回退直到找到不是 tool 的位置（通常是对应的 assistant）
    while split_idx > 0 and body[split_idx].get("role") == "tool":
        split_idx -= 1

    # 如果回退完刚好停在带 tool_calls 的 assistant 上，把它连同后面的 tool 一起完整保留是安全的；
    # 但如果 split_idx == 0，说明整段都在同一组大工具链里，此时不强行切分。
    return split_idx


def _format_messages_for_summary(messages: list[dict[str, Any]]) -> str:
    """把待压缩的历史消息整理成清晰文本交给摘要模型。"""
    lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "unknown")
        content = msg.get("content") or ""
        if msg.get("tool_calls"):
            calls = [
                f"{tc.get('function', {}).get('name')}({tc.get('function', {}).get('arguments', '')})"
                for tc in msg["tool_calls"]
            ]
            lines.append(f"[assistant 调用工具] {'; '.join(calls)}")
            if content:
                lines.append(f"[assistant 思考] {content}")
        elif role == "tool":
            # 摘要前再做一次轻度截断，防止单条工具输出过长
            preview = truncate_tool_output(str(content), max_chars=600)
            lines.append(f"[tool 返回] {preview}")
        else:
            lines.append(f"[{role}] {content}")
    return "\n".join(lines)


class ContextCompactor:
    """长会话滚动摘要压缩器（保持原始 system prompt 稳定以保护 Prompt Caching）。"""

    def __init__(self, llm: Any, config: CompactionConfig | None = None) -> None:
        self.llm = llm
        self.config = config or CompactionConfig()

    def compact_if_needed(
        self, messages: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], CompactionStats]:
        """检查上下文是否超出预算；超限时把早期历史压缩为结构化摘要，近期消息原样保留。"""
        tokens_before = estimate_messages_tokens(messages)
        stats = CompactionStats(
            triggered=False,
            tokens_before=tokens_before,
            tokens_after=tokens_before,
            messages_before=len(messages),
            messages_after=len(messages),
        )

        if tokens_before <= self.config.max_context_tokens:
            return messages, stats

        # 1. 分离原始 system prompt（永远保持原样在第一位，保护 Prompt Caching 前缀！）
        system_msgs: list[dict[str, Any]] = []
        body_start = 0
        if messages and messages[0].get("role") == "system":
            system_msgs = [messages[0]]
            body_start = 1

        body = messages[body_start:]
        split_idx = _find_safe_split_index(body, self.config.keep_recent_messages)
        if split_idx <= 0:
            # 消息太少或全部属于同一组不可拆分的工具调用链，跳过压缩
            return messages, stats

        to_compress = body[:split_idx]
        recent_kept = body[split_idx:]

        # 2. 调用 LLM 将早期消息（含可能已存在的旧摘要）增量合并成一份新摘要
        transcript = _format_messages_for_summary(to_compress)
        summary_text = self.llm.chat_normal(
            [
                {"role": "system", "content": COMPACT_SYSTEM_PROMPT},
                {"role": "user", "content": f"请压缩以下历史对话：\n\n{transcript}"},
            ]
        )

        # 用独立 user/assistant 提示注入摘要，不修改 system_msgs[0]，最大化保留前缀缓存
        summary_msg = {
            "role": "system",
            "content": f"{SUMMARY_PREFIX}{summary_text.strip()}",
        }
        compacted = [*system_msgs, summary_msg, *recent_kept]
        tokens_after = estimate_messages_tokens(compacted)

        logger.info(
            "触发上下文压缩: messages %d -> %d, tokens %d -> %d",
            len(messages),
            len(compacted),
            tokens_before,
            tokens_after,
        )
        return compacted, CompactionStats(
            triggered=True,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            messages_before=len(messages),
            messages_after=len(compacted),
            compressed_count=len(to_compress),
        )


def build_pg_dsn() -> str:
    """复用 pg_db.py 同一套环境变量拼装 PostgreSQL 连接串。"""
    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    db = os.getenv("PG_DB", "ai_chat_demo")
    user = os.getenv("PG_USER", "postgres")
    password = os.getenv("PG_PASSWORD", "postgres")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def create_checkpointer() -> Any:
    """LangGraph Checkpointer 工厂：按环境变量选择 PostgreSQL 持久化或内存降级。

    设置 AGENT_CHECKPOINTER=postgres 时启用 PostgresSaver（服务重启后 HITL 审批断点不丢失）；
    默认或依赖未安装时自动回退 MemorySaver，保证本地开发与单测零阻塞。
    """
    backend = os.getenv("AGENT_CHECKPOINTER", "memory").strip().lower()
    if backend != "postgres":
        return MemorySaver()

    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg_pool import ConnectionPool

        dsn = build_pg_dsn()
        pool = ConnectionPool(conninfo=dsn, max_size=5, kwargs={"autocommit": True})
        saver = PostgresSaver(pool)
        saver.setup()  # 首次运行自动创建 checkpoints / checkpoint_writes 表
        logger.info("LangGraph Checkpointer 已启用 PostgreSQL 持久化")
        return saver
    except Exception as exc:
        logger.warning("初始化 PostgresSaver 失败，自动降级为 MemorySaver: %s", exc)
        return MemorySaver()