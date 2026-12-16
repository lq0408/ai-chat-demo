
"""FastAPI后端app。

根目录 main.py 与 ai-chat-demo CLI 都从这里创建 app，
保证开发态和部署态跑的是同一份代码。
"""
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from uuid import uuid4
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError
from ai_chat_demo.database import init_db
from ai_chat_demo.llm_client import Llmclient
from ai_chat_demo.logging_config import setup_logging
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from ai_chat_demo.rag.embedding import LocalFallbackEmbedding
from ai_chat_demo.rag.vector_store import VectorStore
from ai_chat_demo.rag.pipeline import RagPipeline
from ai_chat_demo.pg_routes import router as pg_router
from ai_chat_demo.analysis.routes import router as analysis_router
from ai_chat_demo.agent.routes import router as agent_router

load_dotenv(encoding="utf-8")  # Load environment variables from a .env file

logger = logging.getLogger("ai_chat_demo.app")

class OrderInfo(BaseModel):
    product: str = Field(min_length=1, description="产品名称不能为空")
    quantity: int = Field(gt=0, description="数量必须大于0")
    delivery_city: str = Field(min_length=1, description="交付城市不能为空")
    delivery_date: date

class ChatRequest(BaseModel):
    question: str = Field(min_length=1, description="用户提问")
    history: list[dict] = Field(default_factory=list, description="聊天历史，Gradio 格式 [{'role': ..., 'content': ...}, ...]")

class ExtractRequest(BaseModel):
    input_text: str = Field(min_length=1, description="待提取的订单文本")

class ChatResponse(BaseModel):
    answer:str
    sources:list[dict]

class BusinessRequest(BaseModel):
    message: str = Field(min_length=1, description="用户消息")
    history: list[dict] = Field(default_factory=list, description="聊天历史")

class BusinessResponse(BaseModel):
    response: str

class DocumentInfo(BaseModel):
    doc_id:str
    chunks:int

class MessageResponse(BaseModel):
    message: str

# 业务助手的系统提示词。
# 工具调用靠的不是传 tools 参数，而是这段指令：模型必须知道"什么情况该调工具"。
# 写成模块级常量，方便其他脚本/测试复用，也避免每次请求重新构造字符串。
BUSINESS_SYSTEM_PROMPT = (
    "你是电商订单与库存业务助手，可以调用工具读取实时数据：\n"
    "- check_inventory(product_name)  查询商品实时库存\n"
    "- get_order(order_id)            按订单号查询订单\n"
    "- create_order(product_name, quantity)  创建订单并扣减库存\n"
    "\n"
    "必须遵守：\n"
    "1. 凡是涉及「库存 / 订单 / 下单」的问题，先调用工具取真实数据，严禁凭记忆或猜测回答。\n"
    "2. 工具返回 success=false 时，把 error 用中文说明给用户，不要编造数据。\n"
    "3. 创建订单前先查库存，库存不足要明确告知还差多少。\n"
)

llm = Llmclient()

rag_emb = LocalFallbackEmbedding(dim=128, ngram=3)
rag_store = VectorStore()
pipe = RagPipeline(embedding_model=rag_emb, vector_store=rag_store, llm_client=llm)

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
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        try:
            yield
        finally:
            # 应用退出时释放 AsyncOpenAI 内部的 HTTP 连接池。
            await llm.aclose()
            from ai_chat_demo.pg_db import close_pool
            close_pool()
            from ai_chat_demo.agent.routes import close_agent_resources
            close_agent_resources()

    app = FastAPI(title="AI Chat Demo", lifespan=lifespan)

    @app.middleware("http")
    async def log_requests(request, call_next):
        """每个请求一行日志：方法 路径 -> 状态码 (耗时)。

        /health 探活太频繁，只记 DEBUG，避免刷屏。
        """
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        path = request.url.path
        if path == "/health":
            logger.debug("%s %s -> %s (%.1fms)", request.method, path, response.status_code, duration_ms)
        else:
            logger.info("%s %s -> %s (%.1fms)", request.method, path, response.status_code, duration_ms)
        return response

    # CORS 允许前端跨域访问
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # Vue 前端地址
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # pg版本的路由
    app.include_router(pg_router)
    # 数据分析的路由
    app.include_router(analysis_router)
    # agent路由
    app.include_router(agent_router)

    @app.get("/")
    async def root():
        return {"message": "AI Chat Demo API", "version": "0.7.0"}

    @app.get("/health")
    async def health():
        docs = await run_in_threadpool(rag_store.count)
        return {"status": "ok", "docs": docs}

    @app.post("/api/chat",response_model=ChatResponse)
    async def chat_rag(req:ChatRequest):
        try:
            # 构造带历史的 messages，作为上下文前缀传给 RAG 问答
            messages = history_to_messages(req.history, req.question)
            # 这里把历史消息拼入问题前，让模型有上下文
            context_parts = []
            for m in messages[:-1]:  # 除最后一条用户问题外，其余作为上下文
                role = m["role"]
                content = m["content"]
                context_parts.append(f"[{role}] {content}")
            context_str = "\n".join(context_parts)
            full_question = f"{context_str}\n\n[用户] {req.question}"
            result = await run_in_threadpool(pipe.answer, full_question.strip(), top_k=5)

            return ChatResponse(answer=result["answer"],sources=result["sources"])
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/documents/upload")
    async def upload_document(file:UploadFile = File(...)):
        """上传知识库文档"""
        if not file.filename:
            raise HTTPException(status_code=400, detail="未选择文件")

        suffix = Path(file.filename).suffix.lower()
        if suffix not in (".txt", ".md", ".markdown", ".csv"):
            raise HTTPException(status_code=400, detail="不支持的文件类型")

        tmp_dir = Path(__file__).resolve().parents[2] / "data" / "uploads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{uuid4().hex}{suffix}"

        content = await file.read()
        tmp_path.write_bytes(content)

        try:
            n = await run_in_threadpool(pipe.ingest, str(tmp_path), doc_id=file.filename)
            return MessageResponse(message=f"导入成功，共{n}个片段")
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.get("/api/documents/list", response_model=list[DocumentInfo])
    async def list_documents():
        """列出导入文档"""
        docs = await run_in_threadpool(rag_store.list_document_count)
        result = []
        for d in docs:
            result.append(DocumentInfo(doc_id=d["doc_id"], chunks=d["count"]))
        return result
                
    @app.post("/api/documents/delete/{doc_id}",response_model=MessageResponse)
    async def delete_document(doc_id:str):
        try:
            n = await run_in_threadpool(rag_store.delete_doc, doc_id)
            if n == 0:
                raise HTTPException(status_code=404,detail=f"文档{doc_id}不存在")
            return MessageResponse(message=f"删除成功，共{n}个片段")
        except HTTPException as e:
            raise
        except Exception as e:
            raise HTTPException(status_code=500,detail=str(e))

    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest):
        """返回流式对象（SSE）。"""
        messages = history_to_messages(req.history, req.question)

        async def event_generator():
            # JSON 编码每个文本片段，避免回答中的换行破坏 SSE 消息边界。
            async for chunk in llm.achat_stream(messages):
                payload = json.dumps({"content": chunk}, ensure_ascii=False)
                yield f"data: {payload}\n\n"

            # 明确通知前端流已正常结束。
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/extract")
    async def extract_json(req: ExtractRequest):
        input_text = req.input_text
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
            result = await run_in_threadpool(
                llm.chat_normal, messages, response_format={"type": "json_object"}
            )
            # chat_normal 可能返回非 JSON 的错误字符串（如“模型未返回内容…”），直接透传
            if isinstance(result, str) and not result.lstrip().startswith("{"):
                return result
            order = OrderInfo.model_validate_json(result)
            return order.model_dump_json(indent=2)
        except ValidationError as e:
            errors = e.errors()

            if any(err["type"] == "json_invalid" for err in errors):
                return  {"error": "模型输出格式异常，请重试。"}

            details = ";".join(
                f"{'.'.join(str(x) for x in err['loc'])} : {err['msg']}"
                for err in errors
            )
            return {"error": f"订单数据校验失败: {details}"}
        except Exception:
            return {"error": "AI服务暂不可用，请稍后重试。"}

    @app.post("/api/business",response_model=BusinessResponse)
    async def business_handler(req:BusinessRequest):
        """订单/库存业务助手，支持 Tool Calling。"""
        try:
            messages = [{"role": "system", "content": BUSINESS_SYSTEM_PROMPT}] + history_to_messages(req.history, req.message)
            result = await run_in_threadpool(llm.chat_with_tools, messages)
            return BusinessResponse(response=result)
        except Exception as e:
            raise HTTPException(status_code=500,detail=str(e))
        
    return app
