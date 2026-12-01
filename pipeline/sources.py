"""Reading raw survey files with pandas. Everything is read as TEXT so that a
column that is numeric in one year and text in another can never break a load;
types are applied later, in the silver layer.

The real format is detected from the file's first bytes, not its extension:
ASER 2018 ships a CSV file named ITAASER2018VMSurvey.xlsx."""
from pathlib import Path

import pandas as pd

from pipeline.schema import sanitize_columns


def sniff_format(path: Path) -> str:
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(b"PK"):
        return "xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    return "csv"


def read_source(path: Path, nrows: int | None = None) -> pd.DataFrame:
    path = Path(path)
    fmt = sniff_format(path)
    if fmt == "csv":
        df = pd.read_csv(path, dtype=str, nrows=nrows, keep_default_na=True,
                         encoding_errors="replace", low_memory=False)
    else:  # xlsx needs openpyxl, xls needs xlrd
        df = pd.read_excel(path, dtype=str, nrows=nrows, sheet_name=0,
                           engine="openpyxl" if fmt == "xlsx" else "xlrd")
    df.columns = sanitize_columns(df.columns)
    df = df.loc[:, [not (c.startswith("unnamed_") and df[c].isna().all()) for c in df.columns]]
    # Force a real string type, so an all-blank column is still written to Parquet as
    # text (not as a 'null' type that Spark cannot merge across years).
    return df.astype("string")


def read_columns(path: Path) -> list[str]:
    return list(read_source(path, nrows=0).columns)
