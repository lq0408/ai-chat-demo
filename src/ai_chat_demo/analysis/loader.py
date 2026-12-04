"""数据分析模块：把表格文件（CSV/TSV/Excel）转成可查询的 DataFrame，并生成数据画像。"""

from pathlib import Path
import pandas as pd


SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls"}


def load_dataset(path: str | Path) -> pd.DataFrame:
    """读取一个表格文件，返回清洗过列名的 DataFrame。支持 CSV/TSV/TXT/Excel。"""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"数据文件不存在: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"不支持的文件格式 '{suffix}'，仅支持: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )

    if suffix in {".xlsx", ".xls"}:
        df = pd.read_excel(file_path)
    else:
        df = _read_csv_with_fallback(file_path)

    if df.empty:
        raise ValueError("数据文件为空，没有任何数据行")

    # 去掉列名前后的隐形空格（Excel 导出文件常见“金额 ”带尾随空格导致 KeyError）
    df.columns = [str(col).strip() for col in df.columns]
    return df


def _read_csv_with_fallback(file_path: Path) -> pd.DataFrame:
    """按常见中文编码顺序尝试读取 CSV/TSV。"""
    # utf-8-sig 能自动剥离 Windows Excel 另存为 UTF-8 CSV 时带上的 BOM (\ufeff)
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return pd.read_csv(file_path, sep=None, engine="python", encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码，请另存为 UTF-8 或 GBK 后重试")


def build_profile(df: pd.DataFrame) -> str:
    """把 DataFrame 的结构特征和基础统计拼成一段给模型看的文本画像。"""
    lines: list[str] = []
    lines.append(f"数据集概览：共 {len(df)} 行，{len(df.columns)} 列")

    missing = (df.isna().mean() * 100).round(2)
    missing = missing[missing > 0]

    lines.append("列信息：")
    for col in df.columns:
        dtype = df[col].dtype
        non_null = df[col].dropna()
        sample = non_null.iloc[0] if not non_null.empty else ""
        nunique = df[col].nunique(dropna=True)

        hints: list[str] = []
        if pd.api.types.is_numeric_dtype(df[col]) and not non_null.empty:
            hints.append(
                f"范围=[{non_null.min()}, {non_null.max()}], 均值={round(float(non_null.mean()), 2)}"
            )
        elif nunique <= 20:
            values = non_null.unique()[:20].tolist()
            hints.append(f"取值={values}")
        elif nunique == len(df):
            hints.append("唯一值=行数（疑似 ID 列）")

        if col in missing:
            hints.append(f"缺失率={missing[col]}%")

        hint_text = "；".join(hints)
        lines.append(f"  - {col} ({dtype}) | {hint_text} | 样例={sample!r}")

    lines.append("")
    lines.append("前 5 行样例：")
    lines.append(df.head(5).to_string(index=False))
    return "\n".join(lines)