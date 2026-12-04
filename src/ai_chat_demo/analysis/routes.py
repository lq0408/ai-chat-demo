"""AI 数据分析助手 FastAPI 路由：提供数据集上传与自然语言分析接口。"""

import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ai_chat_demo.analysis.executor import execute
from ai_chat_demo.analysis.loader import SUPPORTED_EXTENSIONS, build_profile, load_dataset
from ai_chat_demo.analysis.report import generate_report
from ai_chat_demo.llm_client import Llmclient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

UPLOAD_DIR = Path("data/analysis_uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 轻量内存会话缓存：dataset_id -> {"filename", "path", "df", "profile"}
# 演示级够用；若需多进程/重启不丢，可改为每次按 path 从磁盘重新 load_dataset
_DATASETS: dict[str, dict[str, Any]] = {}
_llm = Llmclient()


class AnalyzeRequest(BaseModel):
    dataset_id: str = Field(min_length=1, description="上传接口返回的 dataset_id")
    question: str = Field(min_length=1, description="自然语言分析问题")


class UploadDatasetResponse(BaseModel):
    dataset_id: str
    filename: str
    rows: int
    columns: list[str]
    profile: str


class AnalyzeResponse(BaseModel):
    success: bool
    question: str
    code: str
    result: Any
    report: str
    attempts: int
    error: str = ""


@router.post("/upload", response_model=UploadDatasetResponse)
async def upload_dataset(file: UploadFile = File(...)):
    """上传 CSV / Excel 文件，解析并返回 dataset_id 与数据画像。"""
    filename = file.filename or "dataset.csv"
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 '{suffix}'，请上传 CSV/TSV/Excel 文件",
        )

    dataset_id = uuid4().hex[:12]
    save_path = UPLOAD_DIR / f"{dataset_id}{suffix}"

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上传文件为空")
    save_path.write_bytes(content)

    try:
        df = await run_in_threadpool(load_dataset, save_path)
        profile = build_profile(df)
    except Exception as e:
        save_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"文件解析失败: {e}") from e

    _DATASETS[dataset_id] = {
        "filename": filename,
        "path": save_path,
        "df": df,
        "profile": profile,
    }
    logger.info("上传数据集成功 dataset_id=%s file=%s rows=%d", dataset_id, filename, len(df))

    return UploadDatasetResponse(
        dataset_id=dataset_id,
        filename=filename,
        rows=len(df),
        columns=list(df.columns),
        profile=profile,
    )


@router.post("/ask", response_model=AnalyzeResponse)
async def analyze_dataset(req: AnalyzeRequest):
    """对已上传的数据集提问：生成 pandas 代码 -> 执行 -> 生成 AI 分析报告。"""
    dataset = _DATASETS.get(req.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="数据集不存在或服务已重启，请重新上传")

    exec_res = await run_in_threadpool(
        execute,
        req.question,
        dataset["profile"],
        dataset["df"],
        _llm,
    )

    if not exec_res["success"]:
        return AnalyzeResponse(
            success=False,
            question=req.question,
            code=exec_res["code"],
            result=None,
            report="",
            attempts=exec_res["attempts"],
            error=exec_res["error"],
        )

    report = await run_in_threadpool(
        generate_report,
        req.question,
        dataset["profile"],
        exec_res["code"],
        exec_res["result_text"],
        _llm,
    )

    return AnalyzeResponse(
        success=True,
        question=req.question,
        code=exec_res["code"],
        result=exec_res["result"],
        report=report,
        attempts=exec_res["attempts"],
    )