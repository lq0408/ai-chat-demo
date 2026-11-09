"""FastAPI 路由层（第 8 周 API 分层）。

前缀 /api/v1。路由只负责 HTTP 入参校验、权限检查和调用服务层。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from starlette.concurrency import run_in_threadpool

from ai_chat_demo.pg_models import (
    SessionCreate, SessionOut,
    MessageCreate, MessageOut,
    DocumentOut,
    RagQuery, RagResponse,
    OrderCreate, OrderOut,
)
from ai_chat_demo.pg_service import (
    del_session, get_or_create_demo_user, require_role,
    create_session, list_sessions, get_session, save_message, get_messages,
    import_document, list_documents, rag_answer_pgvector,
    get_order_pg, check_inventory_pg, create_order_pg,
)

router = APIRouter(prefix="/api/v1")


# ---------------- 演示鉴权（第 8 周基础权限） ----------------
def get_current_user():
    """演示用鉴权：固定返回 demo 用户。生产环境应替换为 JWT / Session 令牌校验。"""
    return get_or_create_demo_user()


def _ensure_session_owner(session: dict | None, user: dict) -> dict:
    """会话不存在时返回 404，非本人会话返回 403。"""
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    if session["user_id"] != user["user_id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="无权访问该会话")
    return session


# ---------------- 会话 ----------------
@router.post("/sessions", response_model=SessionOut)
async def api_create_session(payload: SessionCreate, user=Depends(get_current_user)):
    if not require_role(user, ["admin", "user"]):
        raise HTTPException(status_code=403, detail="权限不足")
    # user_id 必须来自服务端认证身份，不能信任客户端传值。
    session_id = await run_in_threadpool(create_session, user["user_id"], payload.title)
    return await run_in_threadpool(get_session, session_id)


@router.get("/sessions", response_model=list[SessionOut])
async def api_list_sessions(user=Depends(get_current_user)):
    return await run_in_threadpool(list_sessions, user["user_id"])


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def api_get_session(session_id: int, user=Depends(get_current_user)):
    sess = await run_in_threadpool(get_session, session_id)
    return _ensure_session_owner(sess, user)

@router.post("/sessions/delete/{session_id}")
async def api_del_session(session_id: int, user=Depends(get_current_user)):
    sess = await run_in_threadpool(get_session, session_id)
    _ensure_session_owner(sess, user)
    await run_in_threadpool(del_session, session_id)


# ---------------- 消息 ----------------
@router.post("/messages", response_model=MessageOut)
async def api_save_message(payload: MessageCreate, user=Depends(get_current_user)):
    sess = await run_in_threadpool(get_session, payload.session_id)
    _ensure_session_owner(sess, user)
    return await run_in_threadpool(
        save_message, payload.session_id, payload.role, payload.content
    )


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
async def api_list_messages(session_id: int, user=Depends(get_current_user)):
    sess = await run_in_threadpool(get_session, session_id)
    _ensure_session_owner(sess, user)
    return await run_in_threadpool(get_messages, session_id)


# ---------------- 文档 ----------------
@router.post("/documents/upload")
async def api_upload_document(file: UploadFile = File(...), user=Depends(get_current_user)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="未选择文件")

    suffix = Path(file.filename).suffix.lower().lstrip(".")
    if suffix not in ("txt", "md", "markdown", "csv"):
        raise HTTPException(status_code=400, detail="不支持的文件类型")

    raw_content = await file.read()
    try:
        content = raw_content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="文件必须使用 UTF-8 编码") from exc

    try:
        count = await run_in_threadpool(
            import_document, user["user_id"], Path(file.filename).name, content
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"message": f"导入成功，共{count}个片段", "chunk_count": count}


@router.get("/documents", response_model=list[DocumentOut])
async def api_list_documents(user=Depends(get_current_user)):
    return await run_in_threadpool(list_documents, user["user_id"])


# ---------------- RAG 问答（pgvector） ----------------
@router.post("/rag/ask", response_model=RagResponse)
async def api_rag_ask(payload: RagQuery, user=Depends(get_current_user)):
    # 若请求绑定会话，先校验所有权；消息由后端统一持久化，避免前后端重复写入。
    if payload.session_id is not None:
        sess = await run_in_threadpool(get_session, payload.session_id)
        _ensure_session_owner(sess, user)
        await run_in_threadpool(
            save_message, payload.session_id, "user", payload.question
        )

    result = await run_in_threadpool(
        rag_answer_pgvector, payload.question, payload.top_k, user["user_id"]
    )

    if payload.session_id is not None:
        await run_in_threadpool(
            save_message, payload.session_id, "assistant", result["answer"]
        )
    return result


# ---------------- 业务助手（承接第 4 周，迁至 PostgreSQL） ----------------
@router.post("/orders", response_model=OrderOut)
async def api_create_order(payload: OrderCreate, user=Depends(get_current_user)):
    if not require_role(user, ["admin", "user"]):
        raise HTTPException(status_code=403, detail="权限不足")

    result = await run_in_threadpool(
        create_order_pg, user["user_id"], payload.product_name, payload.quantity
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])

    owner_filter = None if user["role"] == "admin" else user["user_id"]
    order_result = await run_in_threadpool(
        get_order_pg, result["order_id"], owner_filter
    )
    if not order_result["ok"]:
        raise HTTPException(status_code=500, detail="订单已创建，但读取订单详情失败")
    return order_result["order"]


@router.get("/orders/{order_id}")
async def api_get_order(order_id: int, user=Depends(get_current_user)):
    owner_filter = None if user["role"] == "admin" else user["user_id"]
    result = await run_in_threadpool(get_order_pg, order_id, owner_filter)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/inventory/{product_name}")
async def api_check_inventory(product_name: str, user=Depends(get_current_user)):
    result = await run_in_threadpool(check_inventory_pg, product_name)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["error"])
    return result
