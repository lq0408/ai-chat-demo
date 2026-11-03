from __future__ import annotations

import itertools
import os
import hashlib
import math
import threading
from abc import ABC, abstractmethod

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

class EmbeddingModel(ABC):

    @abstractmethod
    def embed(self, text:str) -> list[float]:
        """单个向量化"""

    @abstractmethod
    def embed_batch(self, texts:list[str]) -> list[list[float]]:
        """批量向量化"""


class ApiEmbedding(EmbeddingModel):
    """调用外部的向量化模型"""

    def __init__(self):
        super().__init__()
        self.client = OpenAI(
            api_key=os.getenv("EMBEDDING_API_KEY"),
            base_url=os.getenv("EMBEDDING_BASE_URL")
        )
        self.model = os.getenv("EMBEDDING_MODEL_NAME") or "nvidia/nemotron-3.5-embed-1b:free"

    def embed(self, text) ->list[float]:
        resp = self.client.embeddings.create(model=self.model,input=text)
        return resp.data[0].embedding

    def embed_batch(self, texts : list[str]) -> list[list[float]]:
        #批量向量化，分批次调用
        result : list[list[float]] = []

        for l in itertools.batched(texts, 200):
            resp = self.client.embeddings.create(model=self.model, input = l)
            for item in resp.data:
                result.append(item.embedding)

        return result

class SentenceTransformerEmbedding(EmbeddingModel):
    """
    sentence-transformers 实现，接口和 LocalFallbackEmbedding 完全对齐，可直接替换
    优先 BAAI/bge-small-zh-v1.5；第一次运行自动下载模型缓存，后续离线可用
    """
    _shared_model = None  # 类级别缓存
    _shared_model_name = None
    _model_lock = threading.Lock()

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-zh-v1.5",
        use_bge_prefix: bool = True,
        # 短文本判定阈值，短文本加query前缀，长文本不加（BGE规范）
        query_len_threshold: int = 60
    ):
        self.model_name = model_name
        self.use_bge_prefix = use_bge_prefix
        self.query_len_threshold = query_len_threshold
        self._model = None
        # BGE官方前缀
        self.query_prefix = "为这个句子生成表示以用于检索相关文章："
        
    def _load_model(self):
        # 首次加载模型通常很重；锁避免并发首请求重复加载多份模型占满内存。
        with SentenceTransformerEmbedding._model_lock:
            if (
                SentenceTransformerEmbedding._shared_model is None
                or SentenceTransformerEmbedding._shared_model_name != self.model_name
            ):
                from sentence_transformers import SentenceTransformer
                SentenceTransformerEmbedding._shared_model = SentenceTransformer(self.model_name)
                SentenceTransformerEmbedding._shared_model_name = self.model_name
            self._model = SentenceTransformerEmbedding._shared_model
        return self._model

    def _preprocess_text(self, text: str) -> str:
        if not self.use_bge_prefix:
            return text
        # 简单策略：短文本当做查询，加前缀；长chunk不加
        if len(text) < self.query_len_threshold:
            return self.query_prefix + text
        return text

    def embed(self, text: str) -> list[float]:
        vecs = self.embed_batch([text])
        return vecs[0]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        model = self._load_model()
        processed = [self._preprocess_text(t) for t in texts]
        # normalize_embeddings=True 等价你原来的 L2归一化，对齐向量库要求
        emb_np = model.encode(
            processed,
            normalize_embeddings=True,
            convert_to_numpy=True
        )
        # numpy array -> list[float]，和兜底类返回类型一致
        return emb_np.tolist()

class LocalFallbackEmbedding(EmbeddingModel): 
    """本地兜底向量：不依赖网络和 API Key。
    原理：将文本拆成字符 n-gram，用哈希映射到固定维度，计算
    各 n-gram 出现频率并 L2 归一化。相似文本的 n-gram 重叠度高，
    向量余弦相似度也高。
    仅用于教学演示和 ¥0 环境下跑通 RAG 流程；生产环境应替换为
    真实 Embedding 模型（QwenEmbedding / sentence-transformers 等）。
    """
    def __init__(self, dim: int = 512, ngram: int = 3):
        self.dim = dim
        self.ngram = ngram

    def _ngrams(self, text: str) -> list[str]:
        text = text.strip()
        return [
            text[i : i + self.ngram]
            for i in range(max(0, len(text) - self.ngram + 1))
        ]

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for gram in self._ngrams(text):
            idx = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16) % self.dim
            vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, text: str) -> list[float]:
        return self._vector(text)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

def cosine_similarity(a: list[float], b: list[float]) -> float:
    """两个向量的余弦相似度，范围 [-1, 1]，越大越相似。

    这是向量检索的核心公式：cos(theta) = (A·B) / (|A| * |B|)。
    """
    if len(a) != len(b):
        raise ValueError("向量维度必须一致")
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))