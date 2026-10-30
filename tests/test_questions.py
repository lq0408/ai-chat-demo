"""第 6 周知识库问答：20 个测试问题批量验证脚本。

用法：
    uv run python tests/test_questions.py

验证方式：
- 用 ApiEmbedding 做检索（外部向量化模型，通过 OpenAI 兼容接口）
- 对每个问题，检查 Top-K 检索结果中是否包含预期文档和关键词
- 不依赖 Qwen API，避免网络波动和配额消耗
"""

from ai_chat_demo.rag.embedding import ApiEmbedding
from ai_chat_demo.rag.vector_store import VectorStore
from ai_chat_demo.rag.pipeline import RagPipeline
from pathlib import Path
import tempfile
import time

# 20 个测试问题：(问题, 预期关键词, 预期命中的文档)
TEST_CASES = [
    # --- employee_handbook.txt ---
    ("新员工试用期多久？", ["3 个月", "试用期"], "employee_handbook.txt"),
    ("公司每周工作几天？", ["五天", "周一至周五"], "employee_handbook.txt"),
    ("迟到超过多久会扣奖金？", ["30 分钟", "半日考勤奖金"], "employee_handbook.txt"),
    ("离职需要提前几天申请？", ["30 天", "书面申请"], "employee_handbook.txt"),

    # --- leave_policy.txt ---
    ("年假可以休几天？", ["5 天", "10 天", "15 天"], "leave_policy.txt"),
    ("病假需要提供什么证明？", ["诊断证明", "病假"], "leave_policy.txt"),
    ("事假每月最多休几天？", ["3 天", "无薪"], "leave_policy.txt"),
    ("婚假多少天？", ["10 天", "领证后 3 个月"], "leave_policy.txt"),
    ("产假多少天？", ["98 天", "女性员工"], "leave_policy.txt"),

    # --- reimbursement.txt ---
    ("报销发票需要在多久内提交？", ["一个月", "财务部门"], "reimbursement.txt"),
    ("报销周期是多少个工作日？", ["7 个工作日", "打款"], "reimbursement.txt"),
    ("报销金额超过多少需要总经理批准？", ["5000 元", "总经理"], "reimbursement.txt"),
    ("发票抬头必须是什么？", ["公司全称", "发票"], "reimbursement.txt"),

    # --- it_support.txt ---
    ("忘记密码怎么办？", ["IT 支持", "密码重置", "8888-1234"], "it_support.txt"),
    ("VPN 账号有效期多久？", ["3 个月", "部门经理"], "it_support.txt"),
    ("电脑故障怎么报修？", ["IT 支持系统", "工单", "2 小时"], "it_support.txt"),
    ("能不能自行安装软件？", ["不得自行", "IT 部门", "审批"], "it_support.txt"),

    # --- expense_guide.txt ---
    ("出差住宿每晚不超过多少元？", ["300 元", "普通员工"], "expense_guide.txt"),
    ("伙食费每天不超过多少元？", ["100 元", "每人每天"], "expense_guide.txt"),
    ("出差结束后多久提交报销？", ["5 个工作日", "报销申请"], "expense_guide.txt"),
    ("个人娱乐费用能报销吗？", ["不予报销", "禁止报销项目"], "expense_guide.txt"),
]


def main():
    tmp_db = Path(tempfile.gettempdir()) / "test_questions_rag.db"
    if tmp_db.exists():
        tmp_db.unlink()

    store = VectorStore(db_path=tmp_db)
    emb = ApiEmbedding()
    pipe = RagPipeline(
        embedding_model=emb,
        vector_store=store,
        chunk_size=300,
        overlap=100,
    )

    # 导入 5 个知识库文档
    knowledge_dir = Path("data/knowledge")
    doc_files = [
        "employee_handbook.txt",
        "leave_policy.txt",
        "reimbursement.txt",
        "it_support.txt",
        "expense_guide.txt",
    ]
    total_chunks = 0
    for fname in doc_files:
        fpath = knowledge_dir / fname
        if fpath.exists():
            n = pipe.ingest(str(fpath), doc_id=fname)
            total_chunks += n
            print(f"导入 {fname}: {n} 片段")
        else:
            print(f"[警告] 文件不存在: {fpath}")

    print(f"\n共导入 {total_chunks} 个片段，开始逐条验证 20 个问题...\n")

    passed = 0
    failed = 0

    for i, (question, expected_keywords, expected_doc) in enumerate(TEST_CASES, 1):
        # OpenRouter 免费模型每分钟限 20 次请求，加延迟避免 429
        if i > 1:
            time.sleep(3.5)

        # 用 search() 做检索验证
        results = pipe.search(question, top_k=5)

        # 检查引用来源中是否包含预期文档
        doc_hits = [s for s in results if expected_doc in s["doc_id"]]
        doc_ok = len(doc_hits) > 0

        # 检查检索到的片段内容中是否包含预期关键词
        all_content = " ".join(s["content"] for s in results)
        keyword_hits = [kw for kw in expected_keywords if kw in all_content]
        keyword_ok = len(keyword_hits) >= max(1, len(expected_keywords) // 2)

        status = "[OK]" if (keyword_ok and doc_ok) else "[FAIL]"
        if status == "[OK]":
            passed += 1
        else:
            failed += 1

        print(f"[{i:2d}] {status} | {question}")
        if not keyword_ok:
            print(f"      关键词缺失：期望 {expected_keywords}，实际命中 {keyword_hits}")
        if not doc_ok:
            print(f"      文档未命中：期望 {expected_doc}，实际来源 {[s['doc_id'] for s in results[:3]]}")

    print(f"\n{'='*50}")
    print(f"验证结果：{passed} 通过，{failed} 失败，共 20 个问题")
    if failed == 0:
        print("*** All 20 test questions passed! ***")
    else:
        print("!!! Some tests failed, please check retrieval quality or adjust chunk_size/overlap. !!!")

    # 清理临时数据库
    if tmp_db.exists():
        tmp_db.unlink()


if __name__ == "__main__":
    main()
