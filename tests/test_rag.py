import unittest
import tempfile
from pathlib import Path
import gc

from ai_chat_demo.rag.parser import parse_file
from ai_chat_demo.rag.chunker import chunk_text, Chunk
from ai_chat_demo.rag.embedding import SentenceTransformerEmbedding, cosine_similarity
from ai_chat_demo.rag.vector_store import VectorStore
from ai_chat_demo.rag.pipeline import RagPipeline


class TestRag(unittest.TestCase):
    """RAG 模块测试。每个用例用独立临时库，互不干扰。"""

    def setUp(self):
        self.tmp_db = Path(__file__).resolve().parents[1] /"data"/ "test_rag.db"
        self.tmp_db.parent.mkdir(parents=True,exist_ok=True)
        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except PermissionError:
                pass
        self.store = VectorStore(db_path=self.tmp_db)
        self.emb = SentenceTransformerEmbedding()
        self.pipe = RagPipeline(
            embedding_model=self.emb,
            vector_store=self.store,
            chunk_size=400,
            overlap=80,
        )

    def tearDown(self):
        # 释放对 VectorStore / pipeline 的引用，帮助垃圾回收关闭
        # 可能残留的 SQLite 连接（Windows 下文件句柄释放有延迟）
        self.store = None
        self.pipe = None
        self.emb = None
        gc.collect()

        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except PermissionError:
                # Windows 下句柄可能尚未释放，不影响测试结果；
                # 下次运行会覆写，或手动删除即可。
                pass

    # --- 解析 ---
    def test_01_parse_txt(self):
        p = Path(tempfile.gettempdir()) / "rag_sample.txt"
        p.write_text("你好世界。这是第二句话。第三句在这里。", encoding="utf-8")
        text = parse_file(p)
        self.assertIn("你好世界", text)
        p.unlink()

    def test_02_parse_unsupported(self):
        p = Path(tempfile.gettempdir()) / "rag_sample.pdf"
        p.write_bytes(b"%PDF-1.4 fake")
        with self.assertRaises(ValueError):
            parse_file(p)
        p.unlink()

    # --- 切片 ---
    def test_03_chunk_basic(self):
        text = "a" * 250
        chunks = chunk_text(text, chunk_size=100, overlap=20)
        self.assertGreaterEqual(len(chunks), 2)
        # 相邻片段有重叠
        self.assertTrue(chunks[0].end > chunks[1].start)

    def test_04_chunk_empty(self):
        self.assertEqual(chunk_text(""), [])
        self.assertEqual(chunk_text("   "), [])

    def test_05_chunk_overlap_guard(self):
        with self.assertRaises(ValueError):
            chunk_text("abc", chunk_size=5, overlap=5)  # overlap 不能等于 chunk_size

    # --- Embedding / 相似度 ---
    def test_06_cosine_identical(self):
        v = [0.6, 0.8]
        self.assertAlmostEqual(cosine_similarity(v, v), 1.0)

    def test_07_cosine_orthogonal(self):
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0)

    def test_08_local_embedding_same_text_similar(self):
        emb = SentenceTransformerEmbedding()
        v1 = emb.embed("订单管理系统设计文档")
        v2 = emb.embed("订单管理系统设计文档")
        self.assertAlmostEqual(cosine_similarity(v1, v2), 1.0)

    def test_09_local_embedding_different_text(self):
        emb = SentenceTransformerEmbedding()
        v1 = emb.embed("苹果香蕉橘子")
        v2 = emb.embed("量子力学相对论")
        self.assertLess(cosine_similarity(v1, v2), cosine_similarity(v1, v1))

    # --- 向量存储与检索 ---
    def test_10_add_and_search(self):
        self.store.add_chunks(
            doc_id="doc1",
            chunks=[Chunk(content="苹果香蕉橘子", index=0, start=0, end=7)],
            embeddings=[self.emb.embed("苹果香蕉橘子")],
        )
        results = self.store.search(self.emb.embed("苹果香蕉"), top_k=3)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["content"], "苹果香蕉橘子")

    def test_11_pipeline_ingest_and_search(self):
        p = Path(tempfile.gettempdir()) / "rag_pipeline_doc.txt"
        p.write_text(
            "公司员工手册：入职后享受五险一金。\n"
            "年假政策：工作满一年可享受带薪年假 5 天。\n"
            "报销流程：发票需在一个月内提交财务。\n",
            encoding="utf-8",
        )
        count = self.pipe.ingest(str(p), doc_id="handbook")
        self.assertGreater(count, 0)
        results = self.pipe.search("年假多少天", top_k=3)
        self.assertGreaterEqual(len(results), 1)
        self.assertTrue(any("年假" in r["content"] for r in results))
        p.unlink()

    def test_12_search_empty_store(self):
        results = self.pipe.search("任何问题", top_k=3)
        self.assertEqual(results, [])