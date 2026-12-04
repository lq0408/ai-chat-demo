"""数据分析执行器：让 LLM 生成 pandas 代码，在受限沙箱中执行，失败时自动纠错重试。"""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import logging
from typing import Any

import numpy as np
import pandas as pd

from ai_chat_demo.llm_client import Llmclient

logger = logging.getLogger(__name__)

# 白名单内置函数：显式替代完整 __builtins__，阻止 __import__ / open / eval / exec 等危险调用
SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "max": max,
    "min": min,
    "range": range,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
}

# 静态拦截高危关键字（作为白名单之外的第二道防线）
FORBIDDEN_TOKENS = (
    "import ",
    "__import__",
    "__subclasses__",
    "__globals__",
    "__builtins__",
    "open(",
    "eval(",
    "exec(",
    "os.",
    "sys.",
    "subprocess",
)

CODE_GEN_SYSTEM_PROMPT = """你是一名资深 Python 数据分析工程师。
给定一个 pandas DataFrame（变量名固定为 `df`）的数据画像和用户问题，请你编写一段**可直接执行的纯 Python/pandas 代码**来计算答案。

严格遵守以下规则：
1. 环境中已经提供变量 `df`（pandas.DataFrame）和模块 `pd`（pandas）、`np`（numpy），**禁止写任何 import 语句**。
2. 必须把最终计算结果赋值给变量 `result`。
3. `result` 应尽量简洁明了：可以是标量（数字/字符串）、字典、列表、Series 或 DataFrame（若结果行数很多，请只保留前 20 行）。
4. 处理日期列时请先用 `pd.to_datetime(..., errors='coerce')` 转换，避免字符串比较出错。
5. 只输出一个 ```python 代码块，不要输出任何额外解释文字。
"""


def execute(
    question: str,
    profile: str,
    df: pd.DataFrame,
    llm: Llmclient,
    max_retries: int = 2,
    timeout: int = 10,
) -> dict[str, Any]:
    """根据用户问题生成 pandas 代码并执行，失败时把错误信息喂回模型自愈重试。"""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": CODE_GEN_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"数据画像：\n{profile}\n\n用户问题：{question}",
        },
    ]

    last_code = ""
    last_error = ""

    for attempt in range(max_retries + 1):
        raw_reply = llm.chat_normal(messages)
        code = _extract_code(raw_reply)
        last_code = code

        # 第一关：静态安全检查
        safety_error = _check_code_safety(code)
        if safety_error:
            last_error = safety_error
            logger.warning("第 %d 次代码安全检查未通过: %s", attempt + 1, safety_error)
        else:
            # 第二关：在独立线程 + 受限作用域中执行
            ok, raw_result, err = _run_with_timeout(code, df, timeout=timeout)
            if ok:
                serialized = _serialize_result(raw_result)
                return {
                    "success": True,
                    "code": code,
                    "result": serialized,
                    "result_text": _format_result_for_llm(raw_result),
                    "attempts": attempt + 1,
                    "error": "",
                }
            last_error = err
            logger.warning("第 %d 次代码执行失败: %s", attempt + 1, err)

        # 把失败的代码和报错追加进对话，让模型修复（自愈闭环）
        messages.append({"role": "assistant", "content": f"```python\n{code}\n```"})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"上面代码执行报错：\n{last_error}\n\n"
                    "请修正代码，确保不写 import，且最终结果赋值给变量 `result`。只输出修正后的 ```python 代码块。"
                ),
            }
        )

    return {
        "success": False,
        "code": last_code,
        "result": None,
        "result_text": "",
        "attempts": max_retries + 1,
        "error": last_error,
    }


def _extract_code(text: str) -> str:
    """从模型回复中提取纯 Python 代码。"""
    if "```python" in text:
        return text.split("```python", 1)[1].split("```", 1)[0].strip()
    if "```" in text:
        return text.split("```", 1)[1].split("```", 1)[0].strip()
    return text.strip()


def _check_code_safety(code: str) -> str:
    """简单的静态关键字拦截，返回空字符串表示通过。"""
    if not code:
        return "模型未生成任何有效代码"
    lowered = code.lower()
    for token in FORBIDDEN_TOKENS:
        if token in lowered:
            return f"检测到禁止使用的语法或标识符: {token!r}"
    return ""


def _run(code: str, df: pd.DataFrame) -> tuple[bool, Any, str]:
    """在受限 globals 中执行代码；每次传入 df.copy() 防止污染原始数据。"""
    scope: dict[str, Any] = {
        "__builtins__": SAFE_BUILTINS,
        "pd": pd,
        "np": np,
        "df": df.copy(),
        "result": None,
    }
    try:
        exec(code, scope, scope)  # noqa: S102
        if scope.get("result") is None:
            return False, None, "代码执行完成，但未给变量 `result` 赋值"
        return True, scope["result"], ""
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


def _run_with_timeout(
    code: str, df: pd.DataFrame, timeout: int = 10
) -> tuple[bool, Any, str]:
    """跨平台（兼容 Windows/Linux）的超时执行包装器。"""
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_run, code, df)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError:
            return False, None, f"代码执行超时（超过 {timeout} 秒），可能存在死循环或超大笛卡尔积计算"


def _serialize_result(value: Any) -> Any:
    """把 pandas/numpy 对象转成 FastAPI 可直接 JSON 序列化的 Python 原生类型。"""
    if isinstance(value, pd.DataFrame):
        limited = value.head(50).copy()
        # 把 Timestamp/NaN 转成 JSON 友好值
        limited = limited.where(pd.notna(limited), None)
        return {
            "type": "table",
            "columns": [str(c) for c in limited.columns],
            "rows": [
                {str(k): _serialize_scalar(v) for k, v in row.items()}
                for row in limited.to_dict(orient="records")
            ],
            "total_rows": int(len(value)),
        }
    if isinstance(value, pd.Series):
        limited = value.head(50)
        return {
            "type": "series",
            "name": str(value.name or "value"),
            "data": [
                {"label": _serialize_scalar(k), "value": _serialize_scalar(v)}
                for k, v in limited.items()
            ],
            "total_items": int(len(value)),
        }
    if isinstance(value, dict):
        return {str(k): _serialize_result(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_result(v) for v in value[:50]]
    return _serialize_scalar(value)


def _serialize_scalar(val: Any) -> Any:
    """处理 numpy 标量、Timestamp 和 NaN。"""
    if val is None:
        return None
    if isinstance(val, (pd.Timestamp,)):
        return val.isoformat()
    if isinstance(val, (np.integer,)):
        return int(val)
    if isinstance(val, (np.floating,)):
        return None if np.isnan(val) else round(float(val), 4)
    if isinstance(val, float) and np.isnan(val):
        return None
    if isinstance(val, (np.bool_,)):
        return bool(val)
    return val


def _format_result_for_llm(value: Any) -> str:
    """把计算结果格式化成清晰文本，供下游 report.py 生成报告。"""
    if isinstance(value, pd.DataFrame):
        return value.head(30).to_string(index=False)
    if isinstance(value, pd.Series):
        return value.head(30).to_string()
    return str(value)