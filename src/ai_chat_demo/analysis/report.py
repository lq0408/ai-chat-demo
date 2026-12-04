"""数据分析报告生成模块：基于真实计算结果，让 LLM 输出结构化业务洞察报告。"""

from ai_chat_demo.llm_client import Llmclient

REPORT_SYSTEM_PROMPT = """你是一名资深商业数据分析师。
请根据用户的问题、数据集概览、实际执行的 pandas 代码以及**真实计算结果**，撰写一份简洁、专业、可直接发给业务负责人的中文分析报告。

严格遵守以下原则：
1. **数据绝对忠实**：报告中提到的所有数字、排名、占比必须严格来自给定的“真实计算结果”，严禁编造、估算或脑补未出现的数据。
2. **结构清晰**，使用 Markdown 按以下 3 个部分输出：
   - **核心结论**：用 1–2 句话直接回答用户问题。
   - **关键数据明细**：列出支撑结论的核心指标（可适当使用 Markdown 表格）。
   - **业务洞察与建议**：指出值得关注的趋势、集中度、异常点或下一步可行的业务动作（2–3 条即可，言简意赅）。
3. 如果计算结果为空或样本量很小，请诚实说明局限性，不要强行下结论。
"""


def generate_report(
    question: str,
    profile: str,
    code: str,
    result_text: str,
    llm: Llmclient,
) -> str:
    """基于真实执行结果生成 Markdown 分析报告。"""
    messages = [
        {"role": "system", "content": REPORT_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"【用户问题】\n{question}\n\n"
                f"【数据集概览】\n{profile}\n\n"
                f"【执行的分析代码】\n```python\n{code}\n```\n\n"
                f"【真实计算结果】\n{result_text}\n"
            ),
        },
    ]
    return llm.chat_normal(messages)