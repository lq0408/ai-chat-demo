"""PostgreSQL 连接层。

第 8 周新增：把第 4–6 周的 SQLite 直连改为 PostgreSQL 连接池。
设计要点：
- ThreadedConnectionPool 供 FastAPI 并发请求复用连接。
- get_connection() 上下文管理器：正常退出自动 commit，异常自动 rollback，
  最后把连接归还池子，不泄漏连接。
- 所有业务 SQL 只在这一层取连接，服务层和路由层不直接碰 psycopg2。
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from psycopg2 import pool
from dotenv import load_dotenv

load_dotenv()

PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = int(os.getenv("PG_PORT", "5432"))
PG_DB = os.getenv("PG_DB", "ai_chat_demo")
PG_USER = os.getenv("PG_USER", "postgres")
PG_PASSWORD = os.getenv("PG_PASSWORD", "postgres")

_connection_pool: pool.AbstractConnectionPool | None = None


def init_pool(minconn: int = 1, maxconn: int = 10) -> None:
    """初始化连接池。首次调用时自动创建，后续复用。"""
    global _connection_pool
    if _connection_pool is None:
        _connection_pool = pool.ThreadedConnectionPool(
            minconn=minconn,
            maxconn=maxconn,
            host=PG_HOST,
            port=PG_PORT,
            dbname=PG_DB,
            user=PG_USER,
            password=PG_PASSWORD,
        )


def _get_conn():
    if _connection_pool is None:
        init_pool()
    return _connection_pool.getconn()


def _put_conn(conn) -> None:
    if _connection_pool is not None:
        _connection_pool.putconn(conn)


@contextmanager
def get_connection():
    """取得一个池内连接；with 块正常结束 commit，异常 rollback，最后归还。"""
    conn = _get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _put_conn(conn)


def close_pool() -> None:
    """关闭连接池（应用退出时调用）。"""
    global _connection_pool
    if _connection_pool is not None:
        _connection_pool.closeall()
        _connection_pool = None