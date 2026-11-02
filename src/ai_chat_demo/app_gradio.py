
"""FastAPI + Gradio 应用装配。

根目录 main.py 与 ai-chat-demo CLI 都从这里创建 app，
保证开发态和部署态跑的是同一份代码。
"""
import json
from contextlib import asynccontextmanager
from datetime import date, datetime

import gradio as gr
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError

from ai_chat_demo.database import init_db
from ai_chat_demo.llm_client import Llmclient
from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware

load_dotenv(encoding="utf-8")  # Load environment variables from a .env file

class OrderInfo(BaseModel):
    product: str = Field(min_length=1, description="产品名称不能为空")
    quantity: int = Field(gt=0, description="数量必须大于0")
    delivery_city: str = Field(min_length=1, description="交付城市不能为空")
    delivery_date: date

def _normalize_content(content : str) -> dict:
    """把 Gradio 的 content 规整成纯文本。

    Gradio 的 history/message 里 content 可能是：
      - str: 普通文本
      - list: [{'path': ...}, '文本']  多模态混合列表
    模型 API 要求 content 是 str，或元素全是 dict 的列表。
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("value")
                if text:
                    parts.append(str(text))
        return "\n".join(parts)
    if isinstance(content, dict):
        text = content.get("text") or content.get("value")
        return str(text) if text else ""
    return str(content) if content else ""

def history_to_messages(history: list, message: str) -> list[dict]:
    """把 Gradio 的聊天历史转成模型用的 messages 格式。

    Gradio 6 的 history 是 [{'role': ..., 'content': ...}, ...]，
    不是元组列表。
    """
    messages = []
    for item in history:
        role = item.get("role")
        if role not in ("user", "assistant"):
            continue
        content = _normalize_content(item.get("content"))
        if content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": _normalize_content(message)})
    return messages

def create_app() -> FastAPI:
    """创建并返回装配好的 FastAPI 应用。"""
    llm = Llmclient()

    from ai_chat_demo.rag.embedding import SentenceTransformerEmbedding
    from ai_chat_demo.rag.vector_store import VectorStore
    from ai_chat_demo.rag.pipeline import RagPipeline

    rag_emb = SentenceTransformerEmbedding()
    rag_store = VectorStore()
    pipe = RagPipeline(embedding_model=rag_emb, vector_store=rag_store, llm_client=llm)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        yield

    app = FastAPI(title="AI Chat Demo", lifespan=lifespan)

    def chat_stream_wrapper(message: str, history: list):
        messages = history_to_messages(history, message)

        partial_text = ""
        for chunk in llm.chat_stream(messages):
            partial_text += chunk
            yield partial_text

    def extract_json_handler(input_text: str):
        messages = [
            {
                "role": "system",
                "content": f"""
                你是一个订单信息提取助手。
                请从用户输入中提取订单信息，并且只返回合法 JSON。
                不要输出 Markdown 代码块或其他解释。

                JSON 必须包含以下字段：
                - product: 商品名称，字符串
                - quantity: 商品数量，正整数
                - delivery_city: 配送城市，字符串
                - delivery_date: 配送日期，字符串，格式为 yyyy-MM-dd。若用户未指定年份，使用当前年份 {datetime.now().year}

                示例：
                {{
                    "product": "显示器",
                    "quantity": 10,
                    "delivery_city": "上海",
                    "delivery_date": "2026-10-12"
                }}
                """
            },
            {
                "role": "user",
                "content": input_text
            }
        ]
        try:
            result = llm.chat_normal(messages, response_format={"type": "json_object"})
            # chat_normal 可能返回非 JSON 的错误字符串（如“模型未返回内容…”），直接透传
            if isinstance(result, str) and not result.lstrip().startswith("{"):
                return result
            order = OrderInfo.model_validate_json(result)
            return order.model_dump_json(indent=2)
        except ValidationError as e:
            errors = e.errors()

            if any(err["type"] == "json_invalid" for err in errors):
                return "模型输出格式异常，请重试。"

            details = ";".join(
                f"{'.'.join(str(x) for x in err['loc'])} : {err['msg']}"
                for err in errors
            )
            return f"订单数据校验失败: {details}"
        except Exception:
            return "AI服务暂不可用，请稍后重试。"

    def business_handler(message: str, history: list):
        messages = history_to_messages(history, message)
        return llm.chat_with_tools(messages)

    with gr.Blocks() as demo:
        gr.Markdown("AI 应用工程师 1-4 周 Demo")
        with gr.Tabs():
            with gr.TabItem("普通对话"):
                gr.ChatInterface(
                    fn=chat_stream_wrapper,
                    title="对话助手",
                    description="带异常捕获、自动重试",
                )

            with gr.TabItem("结构化输出"):
                text_in = gr.Textbox(
                    label="输入文本",
                    lines=6,
                    placeholder="例如：我要买 10 台显示器，下周一送到上海",
                )
                text_out = gr.Textbox(label="输出 JSON", lines=8)
                btn = gr.Button("提取信息")
                btn.click(fn=extract_json_handler, inputs=text_in, outputs=text_out)

            with gr.TabItem("业务助手"):
                gr.ChatInterface(
                    fn=business_handler,
                    title="订单/库存助手",
                    description="可查询订单、库存，并创建新订单",
                )
            with gr.TabItem("知识库问答"):
                with gr.Row():
                    with gr.Column(scale=1):
                        gr.Markdown("### 文档管理")
                        file_upload = gr.File(
                            label="上传知识库文档 (.txt/.md)",
                            file_count="multiple",
                        )
                        btn_ingest = gr.Button("导入选中文档", variant="primary")
                        ingest_msg = gr.Textbox(label="导入结果", interactive=False)
                        doc_list = gr.Dataframe(
                            headers=["doc_id", "chunks"],
                            label="已导入文档",
                            interactive=False,
                        )
                        btn_refresh = gr.Button("刷新列表")

                    with gr.Column(scale=2):
                        gr.Markdown("### 提问")
                        kb_question = gr.Textbox(
                            label="提出问题",
                            lines=3,
                            placeholder="例如：年假政策是什么？报销流程如何？",
                        )
                        btn_ask = gr.Button("提问", variant="primary")
                        kb_answer = gr.Textbox(
                            label="AI 回答",
                            lines=8,
                            interactive=False,
                        )
                        kb_sources = gr.Textbox(
                            label="引用来源",
                            lines=6,
                            interactive=False,
                        )

                def _kb_list_rows():
                    docs = pipe.vector_store.list_docs()
                    rows = []
                    from ai_chat_demo.rag.vector_store import get_connection
                    for d in docs:
                        with get_connection() as conn:
                            cnt = conn.execute(
                                "SELECT COUNT(*) AS c FROM document_chunks WHERE doc_id = ?",
                                (d,),
                            ).fetchone()["c"]
                        rows.append([d, cnt])
                    return rows

                def kb_ingest_handler(files):
                    if not files:
                        return "请先选择文件", []
                    total = 0
                    msg_parts = []
                    from pathlib import Path
                    for f in files:
                        try:
                            # Gradio 可能传入文件对象（有 .name），也可能直接传入路径字符串
                            if hasattr(f, "name"):
                                path = f.name
                            else:
                                path = str(f)
                            name = Path(path).name  # 只用文件名做 doc_id，避免完整路径
                            n = pipe.ingest(path, doc_id=name)
                            total += n
                            msg_parts.append(f"{name}: {n} 片段")
                        except Exception as e:
                            msg_parts.append(f"{f}: 导入失败 - {e}")
                    return "\n".join(msg_parts) + f"\n\n共计 {total} 片段", _kb_list_rows()

                def kb_list_handler():
                    return _kb_list_rows()

                def kb_answer_handler(question: str):
                    if not question or not question.strip():
                        return "请输入问题", ""
                    result = pipe.answer(question.strip(), top_k=5)
                    answer = result["answer"]
                    sources = result["sources"]
                    if not sources:
                        src_text = "（无引用来源，知识库中未找到相关文档）"
                    else:
                        lines = []
                        for s in sources:
                            lines.append(
                                f"[{s['doc_id']}#chunk{s['chunk_index']}] score={s['score']}\n{s['content'][:120]}..."
                            )
                        src_text = "\n\n".join(lines)
                    return answer, src_text

                btn_ingest.click(
                    fn=kb_ingest_handler,
                    inputs=file_upload,
                    outputs=[ingest_msg, doc_list],
                )
                btn_refresh.click(fn=kb_list_handler, outputs=doc_list)
                btn_ask.click(
                    fn=kb_answer_handler,
                    inputs=kb_question,
                    outputs=[kb_answer, kb_sources],
                )

    return gr.mount_gradio_app(app, demo, path="/")
