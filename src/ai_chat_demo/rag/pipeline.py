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

    def __init__(self,embedding_model : EmbeddingModel, vector_store:VectorStore, chunk_size : int = 400, overlap : int = 80):
        self.embedding_model = embedding_model
        self.vector_store = vector_store
        self.chunk_size = chunk_size
        self.overlap = overlap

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
        
        