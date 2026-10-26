from __future__ import annotations

from pathlib import Path

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".csv"}

def parse_file(path : str | Path) -> str :
    """读取 TXT / Markdown 文件，返回纯文本。

    关键逻辑：
    - 显式指定 encoding="utf-8"，避免 Windows 默认 GBK 导致中文乱码。
    - 只负责读取，不做清洗；清洗（去页眉页脚、多余空行）交给调用方。

    易错点：
    - Windows 终端打印中文乱码，通常是终端编码问题（chcp 65001），
      不是文件读取问题；Web 界面不受影响。
    - 不要把 .docx / .pdf 二进制文件当文本读，会得到乱码。
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在{p}")
    if not p.is_file():
        raise IsADirectoryError(f"不是文件{p}")
    suffix = p.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(
            f"暂不支持的文件类型: {suffix}，仅支持 {sorted(SUPPORTED_SUFFIXES)}"
        )
    return p.read_text(encoding = "utf_8")



