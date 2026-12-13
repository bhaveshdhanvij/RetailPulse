"""SQL analytics and RFM customer segmentation queries against DuckDB fact_sales."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from etl import DB_PATH, SUMMARY_PATH


SEGMENT_RULES = [
    {
        "Segment": "Champions",
        "Rule": "Recency <= 30 days, Frequency >= 5 orders, Monetary >= 1,000",
        "Description": "Bought recently, order frequently, and spend the most.",
    },
    {
        "Segment": "Loyal Customers",
        "Rule": "Recency <= 90 days and Frequency >= 4 orders",
        "Description": "Consistent repeat buyers who order regularly.",
    },
    {
        "Segment": "Potential Loyalists",
        "Rule": "Recency <= 60 days and Frequency between 2 and 3 orders",
        "Description": "Recent shoppers showing repeat purchase potential.",
    },
    {
        "Segment": "At Risk",
        "Rule": "Recency > 90 days and Frequency >= 3 orders",
        "Description": "Previously active buyers who have not ordered recently.",
    },
    {
        "Segment": "Hibernating",
        "Rule": "Recency > 180 days (and Frequency < 3 orders)",
        "Description": "Inactive customers with no recent orders.",
    },
    {
        "Segment": "New / Occasional",
        "Rule": "All other active customers (Recency <= 180 days, Frequency < 4)",
        "Description": "Recent single-order or low-frequency buyers.",
    },
]


def _get_connection(db_path: Path = DB_PATH) -> duckdb.DuckDBPyConnection:
    """Open a read-only DuckDB connection to the local database."""
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB database not found at '{db_path}'.")
    return duckdb.connect(str(db_path), read_only=True)


def _country_filter(country: str | None) -> tuple[str, list[Any]]:
    if country and country != "All Countries":
        return "WHERE Country = ?", [country]
    return "", []


def get_available_countries(db_path: Path = DB_PATH) -> list[str]:
    """Return sorted list of countries present in fact_sales."""
    with _get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT DISTINCT Country FROM fact_sales ORDER BY Country ASC"
        ).fetchall()
    return [row[0] for row in rows]


def get_kpis(db_path: Path = DB_PATH, country: str | None = None) -> dict[str, float | int]:
    """Execute SQL query for core sales KPIs."""
    where_clause, params = _country_filter(country)
    query = f"""
        SELECT
            COALESCE(SUM(Revenue), 0.0) AS total_revenue,
            COUNT(DISTINCT InvoiceNo) AS total_orders,
            COUNT(DISTINCT CustomerID) AS unique_customers
        FROM fact_sales
        {where_clause}
    """
    with _get_connection(db_path) as conn:
        total_revenue, total_orders, unique_customers = conn.execute(query, params).fetchone()

    total_revenue = float(total_revenue)
    total_orders = int(total_orders)
    unique_customers = int(unique_customers)
    avg_order_value = (total_revenue / total_orders) if total_orders > 0 else 0.0

    return {
        "total_revenue": round(total_revenue, 2),
        "total_orders": total_orders,
        "unique_customers": unique_customers,
        "avg_order_value": round(avg_order_value, 2),
    }


def get_monthly_revenue(db_path: Path = DB_PATH, country: str | None = None) -> pd.DataFrame:
    """Execute SQL query for monthly revenue and order trends."""
    where_clause, params = _country_filter(country)
    query = f"""
        SELECT
            STRFTIME(DATE_TRUNC('month', InvoiceDate), '%Y-%m') AS YearMonth,
            ROUND(SUM(Revenue), 2) AS Revenue,
            COUNT(DISTINCT InvoiceNo) AS Orders
        FROM fact_sales
        {where_clause}
        GROUP BY DATE_TRUNC('month', InvoiceDate)
        ORDER BY DATE_TRUNC('month', InvoiceDate) ASC
    """
    with _get_connection(db_path) as conn:
        return conn.execute(query, params).df()


def get_top_products(
    db_path: Path = DB_PATH,
    limit: int = 10,
    country: str | None = None,
) -> pd.DataFrame:
    """Execute SQL query for top products ranked by revenue."""
    where_clause, params = _country_filter(country)
    query = f"""
        SELECT
            StockCode,
            ANY_VALUE(Description) AS Description,
            SUM(Quantity) AS TotalQuantity,
            ROUND(SUM(Revenue), 2) AS TotalRevenue
        FROM fact_sales
        {where_clause}
        GROUP BY StockCode
        ORDER BY TotalRevenue DESC
        LIMIT ?
    """
    with _get_connection(db_path) as conn:
        return conn.execute(query, [*params, limit]).df()


def get_country_sales(db_path: Path = DB_PATH) -> pd.DataFrame:
    """Execute SQL query for country-wise revenue, orders, and customers."""
    query = """
        SELECT
            Country,
            ROUND(SUM(Revenue), 2) AS TotalRevenue,
            COUNT(DISTINCT InvoiceNo) AS TotalOrders,
            COUNT(DISTINCT CustomerID) AS UniqueCustomers
        FROM fact_sales
        GROUP BY Country
        ORDER BY TotalRevenue DESC
    """
    with _get_connection(db_path) as conn:
        return conn.execute(query).df()


def assign_rfm_segment(row: pd.Series) -> str:
    """Classify a customer using transparent, rule-based RFM thresholds."""
    recency = row["Recency"]
    frequency = row["Frequency"]
    monetary = row["Monetary"]

    if recency <= 30 and frequency >= 5 and monetary >= 1000:
        return "Champions"
    if recency <= 90 and frequency >= 4:
        return "Loyal Customers"
    if recency <= 60 and frequency >= 2:
        return "Potential Loyalists"
    if recency > 90 and frequency >= 3:
        return "At Risk"
    if recency > 180:
        return "Hibernating"
    return "New / Occasional"


def get_rfm_analysis(
    db_path: Path = DB_PATH,
    country: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute customer RFM metrics in DuckDB and apply transparent segment rules."""
    where_clause, params = _country_filter(country)
    query = f"""
        WITH ref_date AS (
            SELECT MAX(InvoiceDate) + INTERVAL '1 day' AS snapshot_date
            FROM fact_sales
        )
        SELECT
            f.CustomerID,
            DATE_DIFF('day', MAX(f.InvoiceDate), r.snapshot_date) AS Recency,
            COUNT(DISTINCT f.InvoiceNo) AS Frequency,
            ROUND(SUM(f.Revenue), 2) AS Monetary
        FROM fact_sales f
        CROSS JOIN ref_date r
        {where_clause}
        GROUP BY f.CustomerID, r.snapshot_date
        ORDER BY Monetary DESC
    """
    with _get_connection(db_path) as conn:
        rfm_df = conn.execute(query, params).df()

    if rfm_df.empty:
        empty_summary = pd.DataFrame(
            columns=["Segment", "Customers", "AvgRecency", "AvgFrequency", "TotalMonetary"]
        )
        return rfm_df, empty_summary

    rfm_df["Segment"] = rfm_df.apply(assign_rfm_segment, axis=1)

    segment_summary = (
        rfm_df.groupby("Segment", as_index=False)
        .agg(
            Customers=("CustomerID", "count"),
            AvgRecency=("Recency", "mean"),
            AvgFrequency=("Frequency", "mean"),
            TotalMonetary=("Monetary", "sum"),
        )
        .sort_values("TotalMonetary", ascending=False)
        .reset_index(drop=True)
    )
    segment_summary["AvgRecency"] = segment_summary["AvgRecency"].round(1)
    segment_summary["AvgFrequency"] = segment_summary["AvgFrequency"].round(1)
    segment_summary["TotalMonetary"] = segment_summary["TotalMonetary"].round(2)
    return rfm_df, segment_summary


def load_etl_summary(summary_path: Path = SUMMARY_PATH) -> dict[str, Any] | None:
    """Load saved ETL summary JSON if present."""
    if not summary_path.exists():
        return None
    return json.loads(summary_path.read_text(encoding="utf-8"))

