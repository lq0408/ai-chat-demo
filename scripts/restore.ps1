# 从备份恢复 AI Chat Demo 的全栈数据。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Latest
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Timestamp 20261116_221000
#
# ⚠️ 恢复过程会 DROP 并重建数据库，当前数据会被覆盖。

param(
    [string]$Timestamp,
    [switch]$Latest
)

$ErrorActionPreference = "Stop"

$root      = Split-Path -Parent $PSScriptRoot
$backupDir = Join-Path $root "backups"

if ($Latest) {
    $newest = Get-ChildItem $backupDir -Filter "postgres_*.sql" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $newest) { throw "backups 目录里没有找到任何备份文件" }
    $Timestamp = $newest.BaseName -replace "^postgres_", ""
}

if (-not $Timestamp) { throw "必须指定 -Timestamp 或 -Latest" }

$sqlFile  = Join-Path $backupDir "postgres_$Timestamp.sql"
$dataFile = Join-Path $backupDir "data_$Timestamp.tar.gz"

if (-not (Test-Path $sqlFile))  { throw "找不到 SQL 备份: $sqlFile" }
if (-not (Test-Path $dataFile)) { throw "找不到数据备份: $dataFile" }

$pgUser = if ($env:PG_USER) { $env:PG_USER } else { "postgres" }
$pgDb   = if ($env:PG_DB)   { $env:PG_DB }   else { "ai_chat_demo" }

Write-Host "[restore] 目标备份: $Timestamp"
Write-Host "[restore] PostgreSQL: $sqlFile"
Write-Host "[restore] SQLite 数据: $dataFile"

# 先停后端，避免恢复过程中有连接占用数据库
Write-Host "[restore] 停止后端..."
docker compose stop backend | Out-Null

# DROP + CREATE：WITH (FORCE) 强制断开残留连接（PostgreSQL 13+）
Write-Host "[restore] 重建数据库 $pgDb ..."
docker exec ai-chat-db psql -U $pgUser -d postgres -c "DROP DATABASE IF EXISTS $pgDb WITH (FORCE);" | Out-Null
docker exec ai-chat-db psql -U $pgUser -d postgres -c "CREATE DATABASE $pgDb;" | Out-Null

# 导入：先把备份拷进容器，再在容器内执行 psql，避免中文编码在管道上被破坏
Write-Host "[restore] 导入备份 ..."
$sqlTmp = "/tmp/restore_$Timestamp.sql"
docker cp $sqlFile "ai-chat-db:$sqlTmp" | Out-Null
docker exec ai-chat-db psql -U $pgUser -d $pgDb -v ON_ERROR_STOP=1 -f $sqlTmp
docker exec ai-chat-db rm -f $sqlTmp

Write-Host "[restore] 启动后端容器 ..."
docker compose start backend | Out-Null
Start-Sleep -Seconds 8

# 恢复 /app/data：先清空挂载点再解包，避免新旧文件混在一起
Write-Host "[restore] 恢复 /app/data ..."
$tarTmp = "/tmp/restore_$Timestamp.tar.gz"
docker cp $dataFile "ai-chat-backend:$tarTmp" | Out-Null
docker exec ai-chat-backend sh -c "rm -rf /app/data/* && tar xzf $tarTmp -C /app && rm -f $tarTmp"

Write-Host "[restore] 重启后端使 SQLite 重新加载 ..."
docker compose restart backend | Out-Null

docker compose ps
Write-Host "[restore] 完成。验证：curl http://127.0.0.1:8000/health"
