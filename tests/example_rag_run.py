"""example_rag_run.py —— 第 5 周 RAG 快速运行示例，不修改项目源码。"""
from ai_chat_demo.rag.embedding import SentenceTransformerEmbedding
from ai_chat_demo.rag.vector_store import VectorStore
from ai_chat_demo.rag.pipeline import RagPipeline
import tempfile
from pathlib import Path

# 1. 写一份示例文档
doc = Path(tempfile.gettempdir()) / "company_policy.txt"
doc.write_text(
    "员工手册：入职后享受五险一金，试用期 3 个月。\n"
    "年假政策：工作满一年可享受带薪年假 5 天，满五年 10 天。\n"
    "报销流程：发票需在一个月内提交财务部门，报销周期 7 个工作日。\n",
    encoding="utf-8",
)

# 2. 用本地兜底 Embedding（不需要 API Key，¥0 跑通）
emb = SentenceTransformerEmbedding()
store = VectorStore()
pipe = RagPipeline(embedding_model=emb, vector_store=store, chunk_size=400, overlap=80)

# 3. 导入文档
n = pipe.ingest(str(doc), doc_id="handbook")
print(f"导入片段数: {n}")

# 4. 提问，检索 Top-K
results = pipe.search("年假可以休几天？", top_k=3)
print("\nTop-K 检索结果：")
for r in results:
    print(f"  [score={r['score']:.3f}] doc={r['doc_id']} chunk={r['chunk_index']}: {r['content']}")