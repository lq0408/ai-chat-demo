"""FastGPT API 客户端：用于对比手写 RAG 与 FastGPT 方案。

第 6 周「第二次实现」：用 FastGPT Free 重做企业知识库，
对比两种方案的控制力、开发效率、适用场景。
"""

from __future__ import annotations

import json
from typing import Any

import httpx


class FastGPTClient:
    """FastGPT API 客户端。

    FastGPT 官方 API 文档：https://doc.fastgpt.ai/
    主要接口：
      - POST /api/v1/chat/completions：发送问题，获得基于知识库的回答
    """

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.client = httpx.Client(timeout=60)

    def ask(
        self,
        question: str,
        chat_id: str | None = None,
        stream: bool = False,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """向 FastGPT 提问，返回答案和引用来源。

        参数：
          - question：用户问题
          - chat_id：会话 ID，可选，用于多轮对话上下文
          - stream：是否流式返回
          - variables：额外变量（如用户 ID、元数据等）

        返回：
          dict 包含：
            - content: AI 回答文本
            - chatId: 会话 ID
            - data: 引用的文档片段列表（FastGPT 返回的 content 字段）
        """
        payload: dict[str, Any] = {
            "message": question,
            "stream": stream,
        }
        if chat_id:
            payload["chatId"] = chat_id
        if variables:
            payload["variables"] = variables

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        resp = self.client.post(
            f"{self.base_url}/api/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()


# 使用示例（在你的项目中调用）：
# from ai_chat_demo.rag.fastgpt_client import FastGPTClient
#
# client = FastGPTClient(
#     base_url="http://localhost:3000",
#     api_key="sk-or-v1-...",
# )
# result = client.ask("年假可以休几天？")
# print(result["content"])
# print(result.get("data", []))  # 引用来源片段
if __name__ == "__main__":
    from ai_chat_demo.rag.fastgpt_client import FastGPTClient
    client = FastGPTClient(
        base_url="http://localhost:3000",
        api_key="sk-or-v1-...",
    )
    result = client.ask("年假可以休几天？")
    print(result["content"])
    print(result.get("data", []))  # 引用来源片段
