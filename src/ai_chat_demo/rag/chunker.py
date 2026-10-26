from __future__ import annotations

from dataclasses import dataclass

SENTENCE_END = frozenset("。！？.!?\n")

@dataclass
class Chunk:
    """一个切片。"""
    content: str      # 切片文本
    index: int        # 在文档中的顺序号
    start: int        # 在原文中的起始字符索引
    end: int          # 在原文中的结束字符索引（不包含）

def _find_split_point(text:str, start:int, end:int)->int:
    """在 [start, end] 内，从 end 向前找最近的句末标点作为切分点。

    尽量不把一句话拆成两半；找不到标点就硬切在 end。
    """
    for i in range(end-1, start-1, -1):
        if text[i] in SENTENCE_END:
            return i + 1
    return end 

def chunk_text(text:str, chunk_size:int = 400, overlap:int = 80) -> list[Chunk]:
    """把长文本切成带重叠的短片段。

    设计意图：
    - 向量模型有最大 token 限制，长文本必须切片才能 Embedding。
    - overlap 让相邻片段共享边界上下文，避免信息在切片处断裂。

    关键逻辑：
    1. 按字符数滑动窗口，每次前进 (chunk_size - overlap)。
    2. 每个窗口尽量在句末标点处切分，保证语义完整。
    3. 空白文本返回空列表。

    参数指导：
    - chunk_size 太小：上下文不足，检索精度下降。
    - chunk_size 太大：超过模型最大输入，且检索噪声增加。
    - overlap 必须 < chunk_size，否则死循环。

    易错点：
    - overlap >= chunk_size 会导致 start 不前进，死循环；这里做了保护。
    - 中文标点和英文标点都要处理，否则中文文本切分效果差。
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须大于 0")
    if not (chunk_size > overlap >= 0):
        raise ValueError("overlap 必须满足 0 <= overlap < chunk_size")

    text = text.strip()
    if not text:
        return []

    chunks : list[Chunk] = []
    start = 0
    n = len(text)

    while start < n:
        end = min(start + chunk_size, n)
        split  = _find_split_point(text, start, end)

        if split <= start:
            split = end
        content = text[start:split].strip()

        chunks.append(Chunk(content,len(chunks),start,split))

        if split >= n:
            break

        start = split - overlap
        if start < 0 :
            start = 0
        # 保证向前推进，避免重叠过大导致原地踏步
        if chunks and start <= chunks[-1].start:
            start = chunks[-1].end
    return chunks


        