"""服务层：业务逻辑 + PostgreSQL SQL。

第 8 周新增：所有跟数据库打交道的业务代码集中在这里。
路由层只负责 HTTP 入参/出参，不写 SQL；服务层负责事务、权限、pgvector 检索。
"""
from __future__ import annotations

from typing import Optional, List, Dict, Any

from psycopg2.extras import RealDictCursor

from ai_chat_demo.pg_db import get_connection
from ai_chat_demo.llm_client import Llmclient
from ai_chat_demo.rag.embedding import LocalFallbackEmbedding
from ai_chat_demo.rag.chunker import chunk_text

# 与 main.py 中 RagPipeline 使用的同一套嵌入模型（dim=384，与 pgvector 列对齐）
_embedding_model = LocalFallbackEmbedding(dim=384, ngram=3)
_llm_client = Llmclient()


# ============== 用户 ==============
def get_or_create_demo_user() -> dict:
    """获取或创建演示用户（第 8 周基础版，生产应换成 JWT/登录）。"""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE username = %s", ("demo",))
            row = cur.fetchone()
            if row:
                return dict(row)
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) RETURNING *",
                ("demo", "demo", "admin"),
            )
            return dict(cur.fetchone())


def require_role(user: dict[str, Any], allowed_roles: list[str]) -> bool:
    """基础权限：检查用户角色是否在允许列表中。"""
    return user.get("role") in allowed_roles


# ============== 会话 ==============
def create_session(user_id: int, title: str = "新对话") -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO sessions (user_id, title) VALUES (%s, %s) RETURNING session_id",
                (user_id, title),
            )
            return cur.fetchone()[0]


def list_sessions(user_id: int) -> list[dict]:
    """列出指定用户的会话，最近更新的会话排在前面。"""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT session_id, user_id, title, created_at, updated_at
                FROM sessions
                WHERE user_id = %s
                ORDER BY updated_at DESC, session_id DESC
                """,
                (user_id,),
            )
            return [dict(row) for row in cur.fetchall()]


def get_session(session_id: int) -> Optional[dict]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM sessions WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            if row is None:
                return None
            return {
                "session_id": row["session_id"],
                "user_id": row["user_id"],
                "title": row["title"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

def del_session(session_id: int):
    with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM sessions WHERE session_id = %s", (session_id,))

# ============== 消息（对话历史持久化） ==============
def save_message(session_id: int, role: str, content: str) -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "INSERT INTO messages (session_id, role, content) VALUES (%s, %s, %s) RETURNING message_id,session_id,role,content,created_at",
                (session_id, role, content),
            )
            row = cur.fetchone()
            if row is None:
                return None
            cur.execute(
                "UPDATE sessions SET updated_at = NOW() WHERE session_id = %s",
                (session_id,),
            )
            # 显式构造，避免 dict(row) 的兼容性问题
            return {
                "message_id": row["message_id"],
                "session_id": row["session_id"],
                "role": row["role"],
                "content": row["content"],
                "created_at": row["created_at"],
            }


def list_documents(user_id: int) -> list[dict]:
    """列出指定用户上传的文档。"""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT doc_id, user_id, filename, chunk_count, created_at
                FROM documents
                WHERE user_id = %s
                ORDER BY created_at DESC, doc_id DESC
                """,
                (user_id,),
            )
            return [dict(row) for row in cur.fetchall()]


def get_messages(session_id: int, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT * FROM (
                    SELECT * FROM messages
                    WHERE session_id = %s
                    ORDER BY message_id DESC
                    LIMIT %s
                ) recent_messages
                ORDER BY message_id ASC
                """,
                (session_id, limit),
            )
            return [dict(r) for r in cur.fetchall()]


# ============== 文档与 pgvector RAG ==============
def import_document(user_id: int, filename: str, content: str,
                    chunk_size: int = 400, overlap: int = 80) -> int:
    """文档入库：解析 → 切片 → 向量化 → pgvector 存储。返回片段数。"""
    text = content.strip()
    if not text:
        return 0
    chunks = chunk_text(text, chunk_size, overlap)
    if not chunks:
        return 0

    embeddings = _embedding_model.embed_batch([c.content for c in chunks])

    if len(chunks) != len(embeddings):
        raise ValueError("文本片段数量与 Embedding 数量不一致")
    if any(len(embedding) != 384 for embedding in embeddings):
        raise ValueError("Embedding 维度必须为 384，才能写入 vector(384) 列")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO documents (user_id, filename, chunk_count) VALUES (%s, %s, %s) RETURNING doc_id",
                (user_id, filename, len(chunks)),
            )
            doc_id = cur.fetchone()[0]
            for chunk, emb in zip(chunks, embeddings):
                emb_str = "[" + ",".join(str(x) for x in emb) + "]"
                cur.execute(
                    """
                    INSERT INTO document_chunks (doc_id, chunk_index, content, embedding)
                    VALUES (%s, %s, %s, %s::vector)
                    """,
                    (doc_id, chunk.index, chunk.content, emb_str),
                )
    return len(chunks)


def rag_search_pgvector(query: str, top_k: int, user_id: int) -> List[dict]:
    """只在指定用户的知识库内执行 Top-K 余弦检索。"""
    q_emb = _embedding_model.embed(query)
    q_emb_str = "[" + ",".join(str(x) for x in q_emb) + "]"
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 当前 schema 使用 IVFFlat；提高 probes，避免只探测一个聚类而漏检。
            cur.execute("SET LOCAL ivfflat.probes = 100")
            cur.execute(
                """
                SELECT dc.id, dc.doc_id, dc.chunk_index, dc.content,
                       1 - (dc.embedding <=> %s::vector) AS cosine_similarity
                FROM document_chunks dc
                JOIN documents d ON d.doc_id = dc.doc_id
                WHERE d.user_id = %s
                ORDER BY dc.embedding <=> %s::vector
                LIMIT %s
                """,
                (q_emb_str, user_id, q_emb_str, top_k),
            )
            rows = cur.fetchall()

    results: List[dict] = []
    for r in rows:
        results.append({
            "id": r["id"],
            "doc_id": r["doc_id"],
            "chunk_index": r["chunk_index"],
            "content": r["content"],
            "score": round(float(r["cosine_similarity"]), 4),
        })
    return results


def rag_answer_pgvector(query: str, top_k: int, user_id: int) -> dict:
    """基于当前用户的 pgvector 检索结果，交给 LLM 生成带引用的回答。"""
    results = rag_search_pgvector(query, top_k, user_id=user_id)
    if not results:
        return {"answer": "知识库中暂无相关文档，无法回答", "sources": []}

    content_parts: List[str] = []
    sources: List[dict] = []
    for r in results:
        content_parts.append(f"[片段{r['chunk_index']}]{r['content']}")
        sources.append({
            "doc_id": r["doc_id"],
            "chunk_index": r["chunk_index"],
            "content": r["content"],
            "score": r["score"],
        })

    context = "\n\n".join(content_parts)
    messages = [
        {
            "role": "system",
            "content": (
                "你是一个基于知识库的问答助手。"
                "请仅根据提供的文档片段回答用户问题，"
                "如果文档中没有相关信息，请诚实说明不知道。"
                "不要编造不在文档中的事实。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"文档片段：\n{context}\n\n"
                f"问题：{query}\n\n"
                "请基于上述文档片段回答，并在回答中标注引用的片段编号。"
            ),
        },
    ]
    answer_text = _llm_client.chat_normal(messages)
    return {"answer": answer_text, "sources": sources}


# ============== 业务（承接第 4 周，迁至 PostgreSQL） ==============
def get_order_pg(order_id: int, user_id: int | None = None) -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT o.order_id, p.name AS product_name, o.quantity, o.status, o.created_at
                FROM orders o
                JOIN products p ON p.product_id = o.product_id
                WHERE o.order_id = %s
                  AND (%s IS NULL OR o.user_id = %s)
                """,
                (order_id, user_id, user_id),
            )
            row = cur.fetchone()
    if not row:
        return {"ok": False, "error": f"订单 {order_id} 不存在"}
    return {"ok": True, "order": dict(row)}


def check_inventory_pg(product_name: str) -> dict:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT name, stock FROM products WHERE name = %s", (product_name.strip(),))
            row = cur.fetchone()
    if not row:
        return {"ok": False, "error": f"商品 {product_name} 不存在"}
    return {"ok": True, "product": dict(row)}


def create_order_pg(user_id: int, product_name: str, quantity: int) -> dict:
    """下单 + 扣库存，同一事务内完成，失败整体回滚。"""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT product_id, name, stock FROM products WHERE name = %s FOR UPDATE",
                (product_name.strip(),),
            )
            product = cur.fetchone()
            if not product:
                return {"ok": False, "error": f"商品 {product_name} 不存在"}
            if product["stock"] < quantity:
                return {"ok": False,
                        "error": f"库存不足：当前 {product['stock']}，需要 {quantity}"}
            cur.execute(
                "UPDATE products SET stock = stock - %s WHERE product_id = %s",
                (quantity, product["product_id"]),
            )
            cur.execute(
                "INSERT INTO orders (user_id, product_id, quantity) VALUES (%s, %s, %s) RETURNING order_id",
                (user_id, product["product_id"], quantity),
            )
            order_id = cur.fetchone()["order_id"]
    return {
        "ok": True,
        "order_id": order_id,
        "product_name": product["name"],
        "quantity": quantity,
        "remaining_stock": product["stock"] - quantity,
    }