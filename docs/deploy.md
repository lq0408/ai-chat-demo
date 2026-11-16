# 部署手册

两种方案，按「有没有正式客户」选。默认走方案 A，成本 ¥0。

## 方案 A：临时隧道（¥0，验收 / 演示用）

不买服务器、不备案、不开公网端口。本机 Docker 栈保持运行，用 Cloudflare 把 5173 暴露到公网。

```powershell
# 一次性安装（国内直连 GitHub releases 常失败，用镜像下载）
$dest = "$env:LOCALAPPDATA\cloudflared"; New-Item -ItemType Directory -Force -Path $dest | Out-Null
curl.exe -L -o "$dest\cloudflared.exe" `
  "https://ghfast.top/https://github.com/cloudflare/cloudflared/releases/download/2026.11.0/cloudflared-windows-amd64.exe"

# 启动隧道（指向 frontend 的 5173，由 nginx 反代 /api）
& "$env:LOCALAPPDATA\cloudflared\cloudflared.exe" tunnel --url http://localhost:5173 --no-autoupdate
```

输出里会出现：

```
|  Your quick Tunnel has been created! Visit it at:                                |
|  https://treasures-sell-humidity-enough.trycloudflare.com                        |
```

验收：

```powershell
$u = "https://treasures-sell-humidity-enough.trycloudflare.com"
curl.exe -s -o NUL -w "root: %{http_code}`n" $u/
curl.exe -s $u/api/v1/sessions
```

**为什么指向 5173 而不是 8000**：nginx 已经把 `/api` 反代给后端，前端和接口同源，不用处理 CORS，也少暴露一个端口。

**局限**：无可用性保证，URL 每次重启都变，只适合演示。长期可用换方案 B 或命名隧道（需域名）。

## 方案 B：云服务器（有付费客户后再上）

最低配即可（2C2G），系统 Ubuntu 22.04+。

```bash
# 1. 装 Docker
curl -fsSL https://get.docker.com | sh

# 2. 拉代码
git clone https://gitcode.com/lq_ai/ai-chat-demo.git && cd ai-chat-demo

# 3. 配环境变量（务必用强密码，别用 compose 里的默认值）
cp .env.example .env
vi .env   # 填 API_KEY / BASE_URL / MODEL_NAME / PG_PASSWORD

# 4. 起服务
docker compose up -d --build
```

### HTTPS：Caddy 自动签证书

```bash
apt install -y caddy
```

`/etc/caddy/Caddyfile`：

```
你的域名.com {
    reverse_proxy localhost:5173
}
```

```bash
systemctl reload caddy
```

Caddy 会自动申请并续期 Let's Encrypt 证书。**域名需先解析到服务器 IP，且国内服务器需要备案**。

### 安全清单

- 云安全组只开 `22` / `80` / `443`，**不要开 5432**（PostgreSQL 端口）。
- `docker-compose.yml` 里 `5432:5432` 生产环境应改成 `127.0.0.1:5432:5432`，只允许本机访问。
- `.env` 权限 `chmod 600`，绝不入库。

## 日志

```bash
docker compose logs -f backend            # 跟随
docker compose logs --tail 100 backend     # 最近 100 行
docker compose logs backend | grep WARNING # 只看告警
```

格式是统一的 `时间 级别 [模块] 消息`。临时开详细日志不必改代码：

```bash
LOG_LEVEL=DEBUG docker compose up -d --force-recreate backend
```

生产建议把 stdout 接到云日志服务（阿里云 SLS / 腾讯云 CLS / Loki），不要在容器里落文件——容器删了文件就没了。

## 备份与恢复

```powershell
# 备份：PostgreSQL 全量 + /app/data（SQLite 与向量库）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\backup.ps1

# 恢复：DROP 重建数据库并回填，再解包 /app/data
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\restore.ps1 -Latest
```

Linux 上用 `backup.sh` / `restore.sh`，逻辑相同。

建议加定时任务（每天凌晨 3 点）：

```bash
0 3 * * * cd /opt/ai-chat-demo && ./scripts/backup.sh >> /var/log/aichat-backup.log 2>&1
```

## 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 容器 `Up` 但连不上 8000 | `main.py` 的 `host="127.0.0.1"` 是容器回环 | 容器入口用 `cli.py`（`APP_HOST=0.0.0.0`） |
| 前端能开，接口全 502 | 同上，nginx 反代打到容器回环 | 同上 |
| 401「keys start with `sk-or-`」 | shell 里残留 `$env:API_KEY` 覆盖了 `.env` | `Remove-Item Env:API_KEY`，再 `up -d --force-recreate backend` |
| 「我明明配了怎么不生效」 | 优先级搞错：shell 变量 > `.env` > compose 默认值 | `docker compose config` 看合并后的最终值 |
| 改了代码没生效 | 没加 `--build`，compose 复用了旧镜像 | `docker compose up -d --build` |
| 容器重建后数据没了 | `/app/data` 没挂卷 | 确认 `ai_chat_data:/app/data` 在 compose 里 |
| 恢复脚本「跑完了」但数据是空的 | `pg_dump` 少了 `--if-exists`，`DROP TABLE` 报错被 `ON_ERROR_STOP` 中止 | 备份必须带 `--if-exists` |
| 一条日志打三遍 | uvicorn / `basicConfig` 叠加了 handler | `root.handlers.clear()` |
| `docker info` 连不上 npipe | Docker Desktop 后端进程起不来 | 看 `%LOCALAPPDATA%\Docker\log\host` 是否有 `Access is denied` |
| 免费模型不调工具 | 该模型不支持 function calling | 换模型；用 `tool_choice="required"` 验证 |

## M10 验收清单

- [ ] 有公网 URL
- [ ] 外部设备（手机 4G）能打开页面
- [ ] AI 能正常回答（走通 Tool Calling）
- [ ] 日志能看到请求 / 工具 / 重试
- [ ] API Key 未泄露（`.env` 已忽略，`git grep sk-or-` 只命中占位符）
- [ ] `docker compose down && up -d` 后数据仍在
- [ ] 备份文件能恢复到「备份那一刻」的状态
