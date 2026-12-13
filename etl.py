"""ETL pipeline for RetailPulse: ingests UCI Online Retail Excel data and loads DuckDB."""

from __future__ import annotations

import json
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
RAW_DATA_PATH = BASE_DIR / "data" / "raw" / "Online Retail.xlsx"
DB_PATH = BASE_DIR / "data" / "retail_pulse.duckdb"
SUMMARY_PATH = BASE_DIR / "data" / "etl_summary.json"
DATASET_URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"

REQUIRED_COLUMNS = {
    "InvoiceNo",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "UnitPrice",
    "CustomerID",
    "Country",
}


class DataIngestionError(Exception):
    """Raised when the raw dataset is missing, unreadable, or malformed."""


def ensure_dataset_downloaded(
    file_path: Path = RAW_DATA_PATH,
    dataset_url: str = DATASET_URL,
) -> Path:
    """Download and extract the official UCI Online Retail dataset if missing."""
    if file_path.exists() and file_path.stat().st_size > 0:
        return file_path

    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip_path: Path | None = None
    tmp_xlsx_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            dir=file_path.parent, suffix=".zip", delete=False
        ) as tmp_zip:
            tmp_zip_path = Path(tmp_zip.name)

        req = urllib.request.Request(
            dataset_url,
            headers={"User-Agent": "RetailPulse/1.0"},
        )
        with urllib.request.urlopen(req, timeout=120) as response, open(
            tmp_zip_path, "wb"
        ) as out_file:
            shutil.copyfileobj(response, out_file)

        with zipfile.ZipFile(tmp_zip_path, "r") as archive:
            xlsx_members = [
                name
                for name in archive.namelist()
                if name.lower().endswith(".xlsx") and not name.startswith("__MACOSX/")
            ]
            if not xlsx_members:
                raise DataIngestionError(
                    "Downloaded archive does not contain an Excel (.xlsx) dataset file."
                )

            target_member = next(
                (m for m in xlsx_members if Path(m).name == file_path.name),
                xlsx_members[0],
            )
            with tempfile.NamedTemporaryFile(
                dir=file_path.parent, suffix=".xlsx", delete=False
            ) as tmp_xlsx:
                tmp_xlsx_path = Path(tmp_xlsx.name)

            with archive.open(target_member) as src, open(tmp_xlsx_path, "wb") as dst:
                shutil.copyfileobj(src, dst)

        tmp_xlsx_path.replace(file_path)
        tmp_xlsx_path = None
        return file_path
    except DataIngestionError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DataIngestionError(
            f"Failed to download UCI Online Retail dataset from '{dataset_url}': {exc}"
        ) from exc
    except zipfile.BadZipFile as exc:
        raise DataIngestionError(
            f"Downloaded dataset archive from '{dataset_url}' is corrupted: {exc}"
        ) from exc
    finally:
        if tmp_zip_path and tmp_zip_path.exists():
            tmp_zip_path.unlink(missing_ok=True)
        if tmp_xlsx_path and tmp_xlsx_path.exists():
            tmp_xlsx_path.unlink(missing_ok=True)


def database_is_ready(db_path: Path = DB_PATH) -> bool:
    """Return True if DuckDB exists and fact_sales contains records."""
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    try:
        with duckdb.connect(str(db_path), read_only=True) as conn:
            table_exists = conn.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'fact_sales'"
            ).fetchone()[0]
            if not table_exists:
                return False
            row_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
            return int(row_count) > 0
    except duckdb.Error:
        return False


def load_raw_data(file_path: Path = RAW_DATA_PATH) -> pd.DataFrame:
    """Load the raw Excel dataset and validate its existence and schema."""
    if not file_path.exists():
        raise DataIngestionError(
            f"Dataset file not found at '{file_path}'. "
            "Please place 'Online Retail.xlsx' inside 'data/raw/'."
        )

    if file_path.suffix.lower() not in {".xlsx", ".xls"}:
        raise DataIngestionError(
            f"Unsupported file format '{file_path.suffix}'. Expected an Excel (.xlsx) file."
        )

    try:
        df = pd.read_excel(file_path, engine="openpyxl")
    except Exception as exc:
        raise DataIngestionError(f"Failed to read Excel file '{file_path}': {exc}") from exc

    if df.empty:
        raise DataIngestionError(f"Dataset file '{file_path}' contains no rows.")

    missing_cols = REQUIRED_COLUMNS - set(df.columns)
    if missing_cols:
        raise DataIngestionError(
            f"Dataset is missing required columns: {sorted(missing_cols)}"
        )

    return df


def transform_data(raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Clean raw retail records, compute Revenue, and collect ETL metrics."""
    raw_count = int(len(raw_df))
    df = raw_df.copy()

    # 1. Remove exact duplicate rows
    before = len(df)
    df = df.drop_duplicates()
    duplicates_removed = int(before - len(df))

    # 2. Remove rows with missing critical values
    before = len(df)
    df = df.dropna(
        subset=[
            "InvoiceNo",
            "StockCode",
            "Description",
            "Quantity",
            "InvoiceDate",
            "UnitPrice",
            "CustomerID",
            "Country",
        ]
    )
    missing_values_removed = int(before - len(df))

    # Normalize text columns before filtering
    df["InvoiceNo"] = df["InvoiceNo"].astype(str).str.strip()
    df["StockCode"] = df["StockCode"].astype(str).str.strip()
    df["Description"] = df["Description"].astype(str).str.strip()
    df["Country"] = df["Country"].astype(str).str.strip()

    # 3. Remove cancelled invoices (InvoiceNo starting with 'C')
    before = len(df)
    df = df[~df["InvoiceNo"].str.upper().str.startswith("C")]
    cancelled_removed = int(before - len(df))

    # 4. Convert numeric types and remove invalid quantities and prices
    df["Quantity"] = pd.to_numeric(df["Quantity"], errors="coerce")
    df["UnitPrice"] = pd.to_numeric(df["UnitPrice"], errors="coerce")
    df["CustomerID"] = pd.to_numeric(df["CustomerID"], errors="coerce")

    before = len(df)
    df = df.dropna(subset=["Quantity", "UnitPrice", "CustomerID"])
    df = df[(df["Quantity"] > 0) & (df["UnitPrice"] > 0)]
    invalid_qty_price_removed = int(before - len(df))

    # 5. Convert InvoiceDate to datetime and drop unparseable dates
    before = len(df)
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"], errors="coerce")
    df = df.dropna(subset=["InvoiceDate"])
    invalid_dates_removed = int(before - len(df))

    # Standardize final column types
    df["Quantity"] = df["Quantity"].astype("int64")
    df["UnitPrice"] = df["UnitPrice"].astype("float64")
    df["CustomerID"] = df["CustomerID"].astype("int64")

    # 6. Calculate Revenue = Quantity * UnitPrice
    df["Revenue"] = (df["Quantity"] * df["UnitPrice"]).round(2)

    cleaned_count = int(len(df))
    removed_count = int(raw_count - cleaned_count)

    summary: dict[str, Any] = {
        "source_file": RAW_DATA_PATH.relative_to(BASE_DIR).as_posix(),
        "last_run_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "raw_records": raw_count,
        "cleaned_records": cleaned_count,
        "removed_records": removed_count,
        "retention_rate_pct": round((cleaned_count / raw_count) * 100, 2) if raw_count else 0.0,
        "breakdown": {
            "duplicates_removed": duplicates_removed,
            "missing_values_removed": missing_values_removed,
            "cancelled_invoices_removed": cancelled_removed,
            "invalid_quantity_or_price_removed": invalid_qty_price_removed,
            "invalid_dates_removed": invalid_dates_removed,
        },
        "date_min": df["InvoiceDate"].min().strftime("%Y-%m-%d") if cleaned_count else None,
        "date_max": df["InvoiceDate"].max().strftime("%Y-%m-%d") if cleaned_count else None,
    }

    ordered_cols = [
        "InvoiceNo",
        "StockCode",
        "Description",
        "Quantity",
        "InvoiceDate",
        "UnitPrice",
        "CustomerID",
        "Country",
        "Revenue",
    ]
    return df[ordered_cols].reset_index(drop=True), summary


def load_to_duckdb(
    cleaned_df: pd.DataFrame,
    db_path: Path = DB_PATH,
) -> int:
    """Persist cleaned records into a single fact_sales table in DuckDB."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as conn:
        conn.register("cleaned_sales_view", cleaned_df)
        conn.execute("DROP TABLE IF EXISTS fact_sales")
        conn.execute(
            """
            CREATE TABLE fact_sales (
                InvoiceNo VARCHAR,
                StockCode VARCHAR,
                Description VARCHAR,
                Quantity BIGINT,
                InvoiceDate TIMESTAMP,
                UnitPrice DOUBLE,
                CustomerID BIGINT,
                Country VARCHAR,
                Revenue DOUBLE
            )
            """
        )
        conn.execute("INSERT INTO fact_sales SELECT * FROM cleaned_sales_view")
        row_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
    return int(row_count)


def save_etl_summary(summary: dict[str, Any], summary_path: Path = SUMMARY_PATH) -> None:
    """Save ETL summary metrics as JSON for instant dashboard display."""
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def run_etl(
    raw_path: Path = RAW_DATA_PATH,
    db_path: Path = DB_PATH,
    summary_path: Path = SUMMARY_PATH,
) -> dict[str, Any]:
    """Execute the full Extract-Transform-Load pipeline."""
    if raw_path == RAW_DATA_PATH:
        ensure_dataset_downloaded(raw_path)
    raw_df = load_raw_data(raw_path)
    cleaned_df, summary = transform_data(raw_df)
    loaded_rows = load_to_duckdb(cleaned_df, db_path)
    summary["duckdb_loaded_records"] = loaded_rows
    save_etl_summary(summary, summary_path)
    return summary


if __name__ == "__main__":
    result = run_etl()
    print("=== RetailPulse ETL Summary ===")
    print(f"Raw records     : {result['raw_records']:,}")
    print(f"Cleaned records : {result['cleaned_records']:,}")
    print(f"Removed records : {result['removed_records']:,}")
    print(f"DuckDB loaded   : {result['duckdb_loaded_records']:,}")
    print("Breakdown:", result["breakdown"])

