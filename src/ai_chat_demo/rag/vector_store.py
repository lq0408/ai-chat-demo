from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ai_chat_demo.rag.chunker import Chunk

from .embedding import cosine_similarity

DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "rag.db"

@contextmanager
def get_connection(db_path: Path = DEFAULT_DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_db(db_path: Path = DEFAULT_DB_PATH):
    with get_connection(db_path) as conn:
        # WAL 允许读操作与写事务并行，减少知识库查询被导入任务阻塞的概率。
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS document_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                embedding TEXT NOT NULL
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id "
            "ON document_chunks(doc_id)"
        )

class VectorStore:
    """基于 SQLite 的简易向量库：存储片段 + 向量，支持 Top-K 余弦检索。

    设计意图：
    - 第 5 周成本 ¥0，且还未引入 pgvector（第 8 周），所以用 SQLite +
      Python 纯代码计算余弦相似度，数据量小（数千条片段）时完全够用。
    - 向量以 JSON 字符串存一列，方便调试和可读性。

    关键逻辑：
    - add_chunks：把一组 (chunk, embedding) 写入数据库。
    - search：把全表向量取出，用 Python 计算与查询向量的余弦相似度，
      降序取 Top-K。这是“手写向量检索”的核心。

    易错点：
    - 向量维度必须与查询向量一致，否则余弦相似度无意义。
    - 全表扫描 O(N) 在数据量大时会慢，第 8 周引入 pgvector 后用索引优化。
    """
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        init_db(self.db_path)

    def add_chunks(self, doc_id: str, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks 与 embeddings 数量必须一致")
        rows = [
            (
                doc_id,
                chunk.index,
                chunk.content,
                json.dumps(emb, ensure_ascii=False),
            )
            for chunk, emb in zip(chunks, embeddings)
        ]
        with get_connection(self.db_path) as conn:
            # executemany 将批量导入放在同一个事务内，避免每个片段单独提交。
            conn.executemany(
                """
                INSERT INTO document_chunks
                    (doc_id, chunk_index, content, embedding)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )

    def search(self,query_embedding : list[float], top_k : int = 5) -> list[dict]:
        """返回与查询向量最相似的 top_k 个片段。"""
        if top_k <= 0:
            raise ValueError("top_k 必须大于 0")

        with get_connection(self.db_path) as conn:
             rows = conn.execute(
                "SELECT id, doc_id, chunk_index, content, embedding FROM document_chunks"
            ).fetchall()

        scored = []
        for row in rows:
            emb = json.loads(row["embedding"])
            score = cosine_similarity(query_embedding,emb)
            scored.append(
                {
                    "id":row["id"],
                    "doc_id":row["doc_id"],
                    "chunk_index":row["chunk_index"],
                    "content":row["content"],
                    "score":score
                }
            )
        scored.sort(key=lambda item: item["score"],reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM document_chunks").fetchone()
        return row["c"]

    def clear(self) -> None:
        with get_connection(self.db_path) as conn:
            conn.execute("DELETE FROM document_chunks")

    def delete(self, params: list[int]) -> int:
        """按 id 列表删除片段，返回删除行数。"""
        if not params:
            return 0
        placeholders = ",".join(["?" for _ in params])
        with get_connection(self.db_path) as conn:
            cursor = conn.execute(
                f"DELETE FROM document_chunks WHERE id IN ({placeholders})",
                params,
            )
        return cursor.rowcount

    def list_docs(self) -> list[str]:
        """返回所有已导入的 doc_id 列表。"""
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT DISTINCT doc_id FROM document_chunks ORDER BY doc_id"
            ).fetchall()
        return [row["doc_id"] for row in rows]

    def delete_doc(self, doc_id: str) -> int:
        """删除指定 doc_id 的所有片段，返回删除行数。"""
        with get_connection(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM document_chunks WHERE doc_id = ?", (doc_id,)
            )
        return cursor.rowcount

    def list_document_count(self) -> list[dict]:
            with get_connection(self.db_path) as conn:
                 rows = conn.execute(
                    "SELECT doc_id, count(1) as c FROM document_chunks group by doc_id"
                ).fetchall()
    
            result = []
            for row in rows:
                result.append(
                    {
                        "doc_id":row["doc_id"],            
                        "count":row["c"]
                    }
                )
            return result
