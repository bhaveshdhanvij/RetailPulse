"""ETL pipeline for RetailPulse: ingests UCI Online Retail Excel data and loads DuckDB."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
RAW_DATA_PATH = BASE_DIR / "data" / "raw" / "Online Retail.xlsx"
DB_PATH = BASE_DIR / "data" / "retail_pulse.duckdb"
SUMMARY_PATH = BASE_DIR / "data" / "etl_summary.json"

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
        "source_file": str(RAW_DATA_PATH.relative_to(BASE_DIR)),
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

