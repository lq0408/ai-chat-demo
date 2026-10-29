import unittest
import tempfile
from pathlib import Path

from ai_chat_demo.rag.embedding import SentenceTransformerEmbedding
from ai_chat_demo.rag.vector_store import VectorStore
from ai_chat_demo.rag.pipeline import RagPipeline


class TestRagQA(unittest.TestCase):
    """RAG 问答测试（不依赖 LLM，只测 ingest/search/list/delete）。"""

    def setUp(self):
        self.tmp_db = Path(tempfile.gettempdir()) / "test_rag_qa.db"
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
            llm_client=None,
        )

    def tearDown(self):
        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except PermissionError:
                pass

    def test_ingest_and_list_docs(self):
        p = Path(tempfile.gettempdir()) / "kb_doc1.txt"
        p.write_text("公司员工手册：入职后享受五险一金，试用期 3 个月。", encoding="utf-8")
        n = self.pipe.ingest(str(p), doc_id="handbook")
        self.assertGreater(n, 0)
        docs = self.store.list_docs()
        self.assertIn("handbook", docs)
        p.unlink()

    def test_delete_doc(self):
        p = Path(tempfile.gettempdir()) / "kb_doc2.txt"
        p.write_text("临时文档，用于测试删除。", encoding="utf-8")
        self.pipe.ingest(str(p), doc_id="temp")
        self.assertIn("temp", self.store.list_docs())
        deleted = self.store.delete_doc("temp")
        self.assertEqual(deleted, 1)
        self.assertNotIn("temp", self.store.list_docs())
        p.unlink()

    def test_search_returns_relevant(self):
        p = Path(tempfile.gettempdir()) / "kb_doc3.txt"
        p.write_text("年假政策：工作满一年可享受带薪年假 5 天。", encoding="utf-8")
        self.pipe.ingest(str(p), doc_id="policy")
        results = self.pipe.search("年假多少天", top_k=3)
        self.assertGreaterEqual(len(results), 1)
        self.assertTrue(any("年假" in r["content"] for r in results))
        p.unlink()

    def test_answer_requires_llm(self):
        """不传入 LLM 时，answer() 应抛出 RuntimeError。"""
        with self.assertRaises(RuntimeError):
            self.pipe.answer("任何问题")


class TestRagQAWithLlm(unittest.TestCase):
    """需要 LLM 的测试。若环境未配置 API Key，answer 会返回错误字符串，测试仍能结构通过。"""

    def setUp(self):
        self.tmp_db = Path(tempfile.gettempdir()) / "test_rag_qa_llm.db"
        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except PermissionError:
                pass
        self.store = VectorStore(db_path=self.tmp_db)
        self.emb = SentenceTransformerEmbedding()
        from ai_chat_demo.llm_client import Llmclient
        self.llm = Llmclient()
        self.pipe = RagPipeline(
            embedding_model=self.emb,
            vector_store=self.store,
            llm_client=self.llm,
        )

    def tearDown(self):
        if self.tmp_db.exists():
            try:
                self.tmp_db.unlink()
            except PermissionError:
                pass

    def test_answer_with_relevant_docs(self):
        p = Path(tempfile.gettempdir()) / "kb_qa_doc.txt"
        p.write_text(
            "公司报销流程：发票需在一个月内提交财务部门，报销周期 7 个工作日。\n"
            "年假政策：工作满一年可享受带薪年假 5 天，满五年 10 天。\n",
            encoding="utf-8",
        )
        self.pipe.ingest(str(p), doc_id="handbook")
        result = self.pipe.answer("报销流程是什么？", top_k=3)
        self.assertIsInstance(result["answer"], str)
        self.assertGreaterEqual(len(result["sources"]), 1)
        self.assertIn("handbook", result["sources"][0]["doc_id"])
        p.unlink()

    def test_answer_no_relevant_docs(self):
        result = self.pipe.answer("不存在的主题 xyz123", top_k=3)
        self.assertEqual(len(result["sources"]), 0)
        self.assertIn("无相关文档", result["answer"])