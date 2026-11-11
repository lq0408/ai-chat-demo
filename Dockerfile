# 第 9 周：后端镜像
FROM python:3.14-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# 安装 uv
RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ENV PATH="/root/.local/bin:$PATH"

# 先装依赖（利用缓存分层）
COPY pyproject.toml uv.lock ./
# 先安装第三方依赖，暂时不安装项目自身
RUN uv sync --frozen --no-cache --no-install-project

# 再拷贝代码
COPY . .

# 安装当前项目
RUN uv sync --frozen --no-cache

RUN chmod +x /app/scripts/entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/app/scripts/entrypoint.sh"]