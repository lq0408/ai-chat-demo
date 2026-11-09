"""Pydantic v2 分层 Schema。

第 8 周新增：把“请求/响应”按业务层拆分，与路由层、服务层一一对应。
- *Base：公共字段
- *Create / *Input：客户端发来的请求
- *Out：返回给前端的响应（带 from_attributes，可直接从 psycopg2 Row / ORM 对象构造）
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, ConfigDict


# ---------------- 用户层 ----------------
class UserBase(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    role: str = Field(default="user")


class UserCreate(UserBase):
    password: str = Field(min_length=6)


class UserOut(UserBase):
    user_id: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---------------- 会话层 ----------------
class SessionBase(BaseModel):
    title: str = Field(default="新对话", max_length=200)


class SessionCreate(SessionBase):
    """客户端只提交会话标题，user_id 必须来自服务端认证身份。"""
    pass


class SessionOut(SessionBase):
    session_id: int
    user_id: int
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---------------- 消息层 ----------------
class MessageBase(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1)


class MessageCreate(MessageBase):
    session_id: int


class MessageOut(MessageBase):
    message_id: int
    session_id: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---------------- 文档层 ----------------
class DocumentOut(BaseModel):
    doc_id: int
    user_id: int
    filename: str
    chunk_count: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---------------- RAG 问答层 ----------------
class RagQuery(BaseModel):
    question: str = Field(min_length=1)
    session_id: Optional[int] = None
    top_k: int = Field(default=5, ge=1, le=20)


class RagSource(BaseModel):
    doc_id: int
    chunk_index: int
    content: str
    score: float


class RagResponse(BaseModel):
    answer: str
    sources: List[RagSource]


# ---------------- 业务层（承接第 4 周订单/库存） ----------------
class OrderCreate(BaseModel):
    product_name: str = Field(min_length=1)
    quantity: int = Field(gt=0)


class OrderOut(BaseModel):
    order_id: int
    product_name: str
    quantity: int
    status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)