# 备份 AI Chat Demo 的全栈数据：PostgreSQL + SQLite/向量库。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup.ps1
#
# 产出：backups\postgres_<时间戳>.sql  +  backups\data_<时间戳>.tar.gz
# 自动保留最近 14 份（两周每日一次），更早的删除。

$ErrorActionPreference = "Stop"

$stamp     = Get-Date -Format "yyyyMMdd_HHmmss"
$root      = Split-Path -Parent $PSScriptRoot
$backupDir = Join-Path $root "backups"

New-Item -ItemType Directory -Force -Path $backupDir | Out-Null

$pgUser = if ($env:PG_USER) { $env:PG_USER } else { "postgres" }
$pgDb   = if ($env:PG_DB)   { $env:PG_DB }   else { "ai_chat_demo" }

Write-Host "[backup] 时间戳: $stamp"

# ---------- 1. PostgreSQL ----------
# --clean：导出时带上 DROP 语句，恢复时不用手工清库
# --if-exists：DROP 语句变成 DROP ... IF EXISTS。缺了它，导入全新空库时
#             第一条 DROP TABLE 就会报 "relation does not exist"，
#             配合 ON_ERROR_STOP 会让整个恢复在第 21 行中止（数据一行都进不去）
# --no-owner / --no-privileges：避免恢复时因角色不存在而报错
$sqlTmp  = "/tmp/pg_$stamp.sql"
$sqlFile = Join-Path $backupDir "postgres_$stamp.sql"

Write-Host "[backup] pg_dump $pgDb -> $sqlFile"
docker exec ai-chat-db pg_dump -U $pgUser -d $pgDb --clean --if-exists --no-owner --no-privileges -f $sqlTmp
docker cp "ai-chat-db:$sqlTmp" $sqlFile | Out-Null
docker exec ai-chat-db rm -f $sqlTmp

$pgSize = (Get-Item $sqlFile).Length
Write-Host "[backup] PostgreSQL 备份完成，$([math]::Round($pgSize/1KB, 1)) KB"

# ---------- 2. SQLite + 向量库 ----------
# 先在容器里打包，再用 docker cp 取出来：避免二进制流经 PowerShell 管道被改写
$tarTmp   = "/tmp/data_$stamp.tar.gz"
$dataFile = Join-Path $backupDir "data_$stamp.tar.gz"

Write-Host "[backup] tar /app/data -> $dataFile"
docker exec ai-chat-backend tar czf $tarTmp -C /app data
docker cp "ai-chat-backend:$tarTmp" $dataFile | Out-Null
docker exec ai-chat-backend rm -f $tarTmp

$dataSize = (Get-Item $dataFile).Length
Write-Host "[backup] SQLite 备份完成，$([math]::Round($dataSize/1KB, 1)) KB"

# ---------- 3. 清理旧备份（保留最近 14 份）----------
foreach ($prefix in @("postgres_", "data_")) {
    $old = Get-ChildItem $backupDir -Filter "$prefix*" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip 14
    foreach ($f in $old) {
        Remove-Item $f.FullName -Force
        Write-Host "[backup] 已清理旧备份: $($f.Name)"
    }
}

Write-Host "[backup] 完成。恢复方法：.\scripts\restore.ps1 -Timestamp $stamp"
