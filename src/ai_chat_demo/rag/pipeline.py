from ai_chat_demo.llm_client import Llmclient

from .parser import parse_file
from .chunker import chunk_text, Chunk
from .embedding import EmbeddingModel
from .vector_store import VectorStore

class RagPipeline:
    """RAG 端到端管道：文档 → 解析 → 切片 → 向量化 → 存储 → 检索。

    设计意图：
    - 把 RAG 链路上的每一步解耦，方便单独测试、替换、扩展。
    - ingest() 负责“写入”（把文档变成向量存入库）；
      search() 负责“读取”（把问题向量化，检索 Top-K 片段）。
    - 第 5 周里程碑 M5 只要求“输入问题能检索出相关文本”，所以这里
      不集成 Qwen 生成答案；第 6 周再把检索结果交给 Qwen 做问答。
    """

    def __init__(self,*,embedding_model : EmbeddingModel, vector_store:VectorStore, chunk_size : int = 400, overlap : int = 80, llm_client : Llmclient = None):
        self.embedding_model = embedding_model
        self.vector_store = vector_store
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.llm_client = llm_client

    def ingest(self, file_path : str, doc_id : str | None = None) -> int :
        text = parse_file(file_path)
        if not text:
            return 0
        chunks = chunk_text(text, self.chunk_size, self.overlap)
        if not chunks:
            return 0
        if doc_id is None:
            doc_id = file_path
        embeddings = self.embedding_model.embed_batch([chunk.content for chunk in chunks])
        self.vector_store.add_chunks(doc_id=doc_id, chunks=chunks, embeddings=embeddings)
        return len(chunks)

    def search(self, query : str, top_k : int = 5):
        embedding = self.embedding_model.embed(query)
        return self.vector_store.search(embedding, top_k)

    def answer(self, query : str, top_k : int = 5) -> dict:
        """基于知识库回答问题，返回答案和引用来源。

        关键逻辑：
        1. 先用 search() 检索 top_k 个最相关片段。
        2. 把片段拼成上下文，构造 Prompt 发给 Qwen。
        3. 要求 Qwen“仅根据提供的文档片段回答”，避免 hallucination。
        4. 返回答案和引用来源列表（doc_id、chunk_index、content、score）。
        """
        if self.llm_client is None:
            raise RuntimeError("未配置大模型客户端，无法生成答案")
        
        results = self.search(query, top_k)
        if not results:
            return {
                "answer":"知识库中暂无相关文档，无法回答",
                "sources":[]
            }

        content_parts = []
        sources = []
        for r in results:
            content_parts.append(f"[片段{r['chunk_index']}]{r['content']}")
            sources.append(
                {
                    "doc_id": r["doc_id"],
                    "chunk_index": r["chunk_index"],
                    "content": r["content"],
                    "score": round(r["score"], 4),
                }
            )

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

        answer_text = self.llm_client.chat_normal(messages)
        return{
            "answer":answer_text,
            "sources":sources
        }

        