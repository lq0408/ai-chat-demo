#!/usr/bin/env bash
# 从备份恢复 AI Chat Demo 全栈数据。
#
# 用法：
#   ./scripts/restore.sh              # 用最新一份备份
#   ./scripts/restore.sh 20261116_221502
#
# ⚠️ 会 DROP 并重建数据库，当前数据被覆盖。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="$ROOT/backups"

PG_USER="${PG_USER:-postgres}"
PG_DB="${PG_DB:-ai_chat_demo}"

STAMP="${1:-}"
if [ -z "$STAMP" ]; then
    STAMP=$(ls -1t "$BACKUP_DIR"/postgres_*.sql 2>/dev/null | head -1 | xargs -r basename | sed 's/^postgres_//; s/\.sql$//')
fi
[ -z "$STAMP" ] && { echo "backups 目录里没有找到任何备份文件"; exit 1; }

SQL_FILE="$BACKUP_DIR/postgres_$STAMP.sql"
DATA_FILE="$BACKUP_DIR/data_$STAMP.tar.gz"
[ -f "$SQL_FILE" ]  || { echo "找不到 SQL 备份: $SQL_FILE"; exit 1; }
[ -f "$DATA_FILE" ] || { echo "找不到数据备份: $DATA_FILE"; exit 1; }

echo "[restore] 目标备份: $STAMP"

# 先停后端，避免恢复过程中有连接占用数据库
echo "[restore] 停止后端..."
docker compose stop backend >/dev/null

# DROP + CREATE：WITH (FORCE) 强制断开残留连接（PostgreSQL 13+）
echo "[restore] 重建数据库 $PG_DB ..."
docker exec ai-chat-db psql -U "$PG_USER" -d postgres -c "DROP DATABASE IF EXISTS $PG_DB WITH (FORCE);" >/dev/null
docker exec ai-chat-db psql -U "$PG_USER" -d postgres -c "CREATE DATABASE $PG_DB;" >/dev/null

# 拷进容器再导入，避免中文编码在管道上被破坏
echo "[restore] 导入备份 ..."
docker cp "$SQL_FILE" "ai-chat-db:/tmp/restore_$STAMP.sql"
docker exec ai-chat-db psql -U "$PG_USER" -d "$PG_DB" -v ON_ERROR_STOP=1 -f "/tmp/restore_$STAMP.sql"
docker exec ai-chat-db rm -f "/tmp/restore_$STAMP.sql"

echo "[restore] 启动后端容器 ..."
docker compose start backend >/dev/null
sleep 8

# 先清空挂载点再解包，避免新旧文件混在一起
echo "[restore] 恢复 /app/data ..."
docker cp "$DATA_FILE" "ai-chat-backend:/tmp/restore_$STAMP.tar.gz"
docker exec ai-chat-backend sh -c "rm -rf /app/data/* && tar xzf /tmp/restore_$STAMP.tar.gz -C /app && rm -f /tmp/restore_$STAMP.tar.gz"

echo "[restore] 重启后端使 SQLite 重新加载 ..."
docker compose restart backend >/dev/null

docker compose ps
echo "[restore] 完成。验证：curl http://127.0.0.1:8000/health"
