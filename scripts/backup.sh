#!/usr/bin/env bash
# 备份 AI Chat Demo 全栈数据：PostgreSQL + /app/data（SQLite 与向量库）。
#
# 用法：
#   ./scripts/backup.sh
#
# 产出：backups/postgres_<时间戳>.sql + backups/data_<时间戳>.tar.gz
# 保留最近 14 份，更早的自动清理。
# 建议加到 crontab：0 3 * * * cd /opt/ai-chat-demo && ./scripts/backup.sh

set -euo pipefail

STAMP=$(date +%Y%m%d_%H%M%S)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="$ROOT/backups"

PG_USER="${PG_USER:-postgres}"
PG_DB="${PG_DB:-ai_chat_demo}"

mkdir -p "$BACKUP_DIR"
echo "[backup] 时间戳: $STAMP"

# ---------- 1. PostgreSQL ----------
# --clean：导出带 DROP 语句
# --if-exists：DROP 变成 IF EXISTS。缺了它，导入全新空库时第一条 DROP 就报
#              "relation does not exist"，配合 ON_ERROR_STOP 会让恢复直接中止
# --no-owner / --no-privileges：避免恢复时角色不存在报错
SQL_FILE="$BACKUP_DIR/postgres_$STAMP.sql"
echo "[backup] pg_dump $PG_DB -> $SQL_FILE"
docker exec ai-chat-db pg_dump -U "$PG_USER" -d "$PG_DB" \
    --clean --if-exists --no-owner --no-privileges -f "/tmp/pg_$STAMP.sql"
docker cp "ai-chat-db:/tmp/pg_$STAMP.sql" "$SQL_FILE"
docker exec ai-chat-db rm -f "/tmp/pg_$STAMP.sql"
echo "[backup] PostgreSQL 备份完成，$(du -h "$SQL_FILE" | cut -f1)"

# ---------- 2. SQLite + 向量库 ----------
DATA_FILE="$BACKUP_DIR/data_$STAMP.tar.gz"
echo "[backup] tar /app/data -> $DATA_FILE"
docker exec ai-chat-backend tar czf "/tmp/data_$STAMP.tar.gz" -C /app data
docker cp "ai-chat-backend:/tmp/data_$STAMP.tar.gz" "$DATA_FILE"
docker exec ai-chat-backend rm -f "/tmp/data_$STAMP.tar.gz"
echo "[backup] SQLite 备份完成，$(du -h "$DATA_FILE" | cut -f1)"

# ---------- 3. 清理旧备份（保留最近 14 份）----------
for prefix in postgres_ data_; do
    ls -1t "$BACKUP_DIR"/${prefix}* 2>/dev/null | tail -n +15 | while read -r f; do
        rm -f "$f"
        echo "[backup] 已清理旧备份: $(basename "$f")"
    done
done

echo "[backup] 完成。恢复方法：./scripts/restore.sh $STAMP"
