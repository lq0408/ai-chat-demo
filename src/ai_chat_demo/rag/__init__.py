"""RAG 模块：手写基础检索增强生成（RAG）管道。

文档 → 解析 → 切片 → Embedding → 向量存储 → Top-K 检索
"""

from .parser import parse_file
from .chunker import chunk_text, Chunk
from .embedding import (
    EmbeddingModel,
    ApiEmbedding,
    SentenceTransformerEmbedding,
    LocalFallbackEmbedding,
    cosine_similarity,
)
from .vector_store import VectorStore
from .pipeline import RagPipeline

__all__ = [
    "parse_file",
    "chunk_text",
    "Chunk",
    "EmbeddingModel",
    "ApiEmbedding",
    "SentenceTransformerEmbedding",
    "LocalFallbackEmbedding",
    "cosine_similarity",
    "VectorStore",
    "RagPipeline",
]