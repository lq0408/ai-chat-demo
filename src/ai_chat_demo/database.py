from contextlib import contextmanager
import sqlite3
from pathlib import Path

DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "ai_chat_demo.db"
)

@contextmanager
def get_connection():
    """创建 SQLite 连接，用完自动关闭。"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_db():
    """创建数据表，并初始化示例商品。"""
    with get_connection() as conn:
        # WAL 让订单查询与写入并发时减少读写互相阻塞。
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                product_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                stock INTEGER NOT NULL CHECK (stock >= 0)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL DEFAULT 'created',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id)
                    REFERENCES products(product_id)
            )
        """)

        conn.executemany(
            """
            INSERT OR IGNORE INTO products
                (product_id, name, stock)
            VALUES (?, ?, ?)
            """,
            [
                (1, "显示器", 20),
                (2, "键盘", 50),
                (3, "鼠标", 100),
                (4, "笔记本电脑", 10),
            ],
        )

def get_order(order_id: int) -> dict:
    """根据订单编号查询订单。"""
    if isinstance(order_id, bool) or not isinstance(order_id, int):
        raise ValueError("order_id 必须是整数")

    if order_id <= 0:
        raise ValueError("order_id 必须大于 0")

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                o.order_id,
                p.name AS product_name,
                o.quantity,
                o.status,
                o.created_at
            FROM orders AS o
            JOIN products AS p
                ON p.product_id = o.product_id
            WHERE o.order_id = ?
            """,
            (order_id,),
        ).fetchone()

    if row is None:
        return {
            "ok": False,
            "error": f"订单 {order_id} 不存在",
        }

    return {
        "ok": True,
        "order": dict(row),
    }


def check_inventory(product_name: str) -> dict:
    """按商品名称查询库存。"""
    if not isinstance(product_name, str) or not product_name.strip():
        raise ValueError("商品名称不能为空")

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT name, stock
            FROM products
            WHERE name = ?
            """,
            (product_name.strip(),),
        ).fetchone()

    if row is None:
        return {
            "ok": False,
            "error": f"商品 {product_name} 不存在",
        }

    return {
        "ok": True,
        "product": dict(row),
    }


def create_order(product_name: str, quantity: int) -> dict:
    """创建订单、扣减库存；失败时回滚整个事务。"""
    if not isinstance(product_name, str) or not product_name.strip():
        raise ValueError("商品名称不能为空")

    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or quantity <= 0
    ):
        raise ValueError("quantity 必须是正整数")

    with get_connection() as conn:
        # 获取写锁，减少并发下库存超卖的风险。
        conn.execute("BEGIN IMMEDIATE")

        product = conn.execute(
            """
            SELECT product_id, name, stock
            FROM products
            WHERE name = ?
            """,
            (product_name.strip(),),
        ).fetchone()

        if product is None:
            return {
                "ok": False,
                "error": f"商品 {product_name} 不存在",
            }

        if product["stock"] < quantity:
            return {
                "ok": False,
                "error": (
                    f"库存不足：当前库存 {product['stock']}，"
                    f"需要 {quantity}"
                ),
            }

        conn.execute(
            """
            UPDATE products
            SET stock = stock - ?
            WHERE product_id = ?
            """,
            (quantity, product["product_id"]),
        )

        cursor = conn.execute(
            """
            INSERT INTO orders (product_id, quantity)
            VALUES (?, ?)
            """,
            (product["product_id"], quantity),
        )

        order_id = cursor.lastrowid

        return {
            "ok": True,
            "order_id": order_id,
            "product_name": product["name"],
            "quantity": quantity,
            "remaining_stock": product["stock"] - quantity,
        }