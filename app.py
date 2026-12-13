"""RetailPulse - Retail Sales and Customer Analytics Dashboard."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from analytics import (
    SEGMENT_RULES,
    get_available_countries,
    get_country_sales,
    get_kpis,
    get_monthly_revenue,
    get_rfm_analysis,
    get_top_products,
    load_etl_summary,
)
from etl import DataIngestionError, database_is_ready, run_etl

BLUE_PALETTE = ["#1E3A8A", "#2563EB", "#3B82F6", "#60A5FA", "#93C5FD", "#BFDBFE"]

st.set_page_config(
    page_title="RetailPulse | Retail Sales & Customer Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        .stApp {
            background-color: #F8FAFC;
        }
        [data-testid="stSidebar"] {
            background-color: #FFFFFF;
            border-right: 1px solid #E2E8F0;
        }
        .header-banner {
            background: linear-gradient(135deg, #1E3A8A 0%, #2563EB 100%);
            padding: 1.5rem 2rem;
            border-radius: 12px;
            color: #FFFFFF;
            margin-bottom: 1.5rem;
            box-shadow: 0 4px 12px rgba(30, 58, 138, 0.15);
        }
        .header-banner h1 {
            margin: 0;
            font-size: 1.9rem;
            font-weight: 700;
            color: #FFFFFF;
        }
        .header-banner p {
            margin: 0.35rem 0 0 0;
            font-size: 0.98rem;
            color: #DBEAFE;
        }
        .kpi-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 4px solid #2563EB;
            border-radius: 10px;
            padding: 1rem 1.25rem;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.05);
        }
        .kpi-label {
            font-size: 0.85rem;
            font-weight: 600;
            color: #475569;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .kpi-value {
            font-size: 1.75rem;
            font-weight: 700;
            color: #1E3A8A;
            margin-top: 0.25rem;
        }
        .section-title {
            color: #1E3A8A;
            font-weight: 700;
            margin-top: 0.5rem;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def _apply_blue_theme(fig: go.Figure, height: int = 380) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        height=height,
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color="#1E293B", family="sans-serif"),
        margin=dict(l=20, r=20, t=45, b=20),
        title_font=dict(size=16, color="#1E3A8A"),
    )
    fig.update_xaxes(showgrid=False, linecolor="#CBD5E1")
    fig.update_yaxes(gridcolor="#E2E8F0", linecolor="#CBD5E1")
    return fig


def _ensure_database_ready() -> dict | None:
    """Download dataset if missing and run ETL if DuckDB or fact_sales is not ready."""
    if not database_is_ready():
        with st.spinner("Preparing UCI Online Retail dataset and DuckDB database..."):
            return run_etl()
    return load_etl_summary()


def main() -> None:
    st.markdown(
        """
        <div class="header-banner">
            <h1>RetailPulse – Retail Sales &amp; Customer Analytics</h1>
            <p>UCI Online Retail Dataset &bull; Pandas ETL &bull; DuckDB SQL Analytics &bull; RFM Segmentation</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    try:
        etl_summary = _ensure_database_ready()
    except DataIngestionError as err:
        st.error(f"Data Ingestion Error: {err}")
        st.stop()
    except Exception as err:
        st.error(f"Unexpected initialization error: {err}")
        st.stop()

    with st.sidebar:
        st.markdown("### Dashboard Controls")
        countries = ["All Countries"] + get_available_countries()
        selected_country = st.selectbox("Filter by Country", countries, index=0)

        st.divider()
        st.markdown("### ETL Pipeline")
        if st.button("Re-run ETL Pipeline", type="primary", width="stretch"):
            try:
                with st.spinner("Running ETL pipeline on Online Retail.xlsx..."):
                    etl_summary = run_etl()
                st.success("ETL completed and DuckDB updated.")
                st.rerun()
            except DataIngestionError as err:
                st.error(f"ETL failed: {err}")

        if etl_summary:
            st.caption(
                f"Date Range: {etl_summary.get('date_min')} to {etl_summary.get('date_max')}"
            )
            st.caption(f"Last ETL Run: {etl_summary.get('last_run_utc')}")

    # --- Core KPIs ---
    kpis = get_kpis(country=selected_country)
    col1, col2, col3, col4 = st.columns(4)
    kpi_items = [
        (col1, "Total Revenue", f"£{kpis['total_revenue']:,.2f}"),
        (col2, "Total Orders", f"{kpis['total_orders']:,}"),
        (col3, "Unique Customers", f"{kpis['unique_customers']:,}"),
        (col4, "Average Order Value", f"£{kpis['avg_order_value']:,.2f}"),
    ]
    for col, label, value in kpi_items:
        with col:
            st.markdown(
                f"""
                <div class="kpi-card">
                    <div class="kpi-label">{label}</div>
                    <div class="kpi-value">{value}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.markdown("<br>", unsafe_allow_html=True)

    tab_sales, tab_geo, tab_rfm, tab_etl = st.tabs(
        [
            "Sales & Top Products",
            "Country-wise Sales",
            "Customer Segmentation (RFM)",
            "ETL Summary",
        ]
    )

    # --- Tab 1: Monthly Sales & Top 10 Products ---
    with tab_sales:
        monthly_df = get_monthly_revenue(country=selected_country)
        top_products_df = get_top_products(limit=10, country=selected_country)

        c1, c2 = st.columns(2)
        with c1:
            fig_monthly = px.line(
                monthly_df,
                x="YearMonth",
                y="Revenue",
                markers=True,
                title=f"Monthly Revenue Trend ({selected_country})",
                labels={"YearMonth": "Month", "Revenue": "Revenue (£)"},
            )
            fig_monthly.update_traces(
                line=dict(color="#2563EB", width=3),
                marker=dict(size=7, color="#1E3A8A"),
                fill="tozeroy",
                fillcolor="rgba(37, 99, 235, 0.10)",
            )
            st.plotly_chart(_apply_blue_theme(fig_monthly), width="stretch")

        with c2:
            if not top_products_df.empty:
                chart_df = top_products_df.sort_values("TotalRevenue", ascending=True)
                chart_df["Label"] = chart_df["Description"].str.slice(0, 32)
                fig_products = px.bar(
                    chart_df,
                    x="TotalRevenue",
                    y="Label",
                    orientation="h",
                    title=f"Top 10 Products by Revenue ({selected_country})",
                    labels={"TotalRevenue": "Revenue (£)", "Label": "Product"},
                    color_discrete_sequence=["#2563EB"],
                    hover_data={"StockCode": True, "TotalQuantity": ":,"},
                )
                st.plotly_chart(_apply_blue_theme(fig_products), width="stretch")
            else:
                st.info("No product data available for the selected filter.")

        st.markdown("#### Top 10 Products Table")
        st.dataframe(
            top_products_df,
            width="stretch",
            hide_index=True,
            column_config={
                "TotalQuantity": st.column_config.NumberColumn("Units Sold", format="%d"),
                "TotalRevenue": st.column_config.NumberColumn("Revenue (£)", format="£%.2f"),
            },
        )

    # --- Tab 2: Country-wise Sales ---
    with tab_geo:
        country_df = get_country_sales()
        exclude_uk = st.checkbox(
            "Exclude United Kingdom from chart (to inspect international markets clearly)",
            value=False,
        )
        plot_country_df = (
            country_df[country_df["Country"] != "United Kingdom"]
            if exclude_uk
            else country_df
        ).head(15)

        fig_country = px.bar(
            plot_country_df,
            x="Country",
            y="TotalRevenue",
            title="Top 15 Countries by Revenue",
            labels={"TotalRevenue": "Revenue (£)", "Country": "Country"},
            color="TotalRevenue",
            color_continuous_scale=["#93C5FD", "#2563EB", "#1E3A8A"],
            hover_data={"TotalOrders": ":,", "UniqueCustomers": ":,"},
        )
        fig_country.update_coloraxes(showscale=False)
        st.plotly_chart(_apply_blue_theme(fig_country, height=400), width="stretch")

        st.markdown("#### Country-wise Sales Breakdown")
        st.dataframe(
            country_df,
            width="stretch",
            hide_index=True,
            column_config={
                "TotalRevenue": st.column_config.NumberColumn("Revenue (£)", format="£%.2f"),
                "TotalOrders": st.column_config.NumberColumn("Orders", format="%d"),
                "UniqueCustomers": st.column_config.NumberColumn("Customers", format="%d"),
            },
        )

    # --- Tab 3: Customer Segmentation (RFM) ---
    with tab_rfm:
        rfm_df, segment_summary = get_rfm_analysis(country=selected_country)
        if rfm_df.empty:
            st.info("No customer RFM records available for the selected filter.")
        else:
            r1, r2 = st.columns(2)
            with r1:
                fig_seg_count = px.bar(
                    segment_summary.sort_values("Customers", ascending=True),
                    x="Customers",
                    y="Segment",
                    orientation="h",
                    title=f"Customer Count by RFM Segment ({selected_country})",
                    color_discrete_sequence=["#2563EB"],
                    labels={"Customers": "Number of Customers", "Segment": "Segment"},
                )
                st.plotly_chart(_apply_blue_theme(fig_seg_count), width="stretch")

            with r2:
                fig_seg_rev = px.pie(
                    segment_summary,
                    values="TotalMonetary",
                    names="Segment",
                    hole=0.45,
                    title=f"Revenue Share by Segment ({selected_country})",
                    color_discrete_sequence=BLUE_PALETTE,
                )
                fig_seg_rev.update_layout(
                    template="plotly_white",
                    height=380,
                    paper_bgcolor="#FFFFFF",
                    title_font=dict(size=16, color="#1E3A8A"),
                )
                st.plotly_chart(fig_seg_rev, width="stretch")

            st.markdown("#### Segment Performance Summary")
            st.dataframe(
                segment_summary,
                width="stretch",
                hide_index=True,
                column_config={
                    "Customers": st.column_config.NumberColumn("Customers", format="%d"),
                    "AvgRecency": st.column_config.NumberColumn("Avg Recency (Days)", format="%.1f"),
                    "AvgFrequency": st.column_config.NumberColumn("Avg Frequency (Orders)", format="%.1f"),
                    "TotalMonetary": st.column_config.NumberColumn("Total Monetary (£)", format="£%.2f"),
                },
            )

            st.markdown("#### Transparent Segmentation Rules")
            st.dataframe(
                pd.DataFrame(SEGMENT_RULES),
                width="stretch",
                hide_index=True,
            )

            with st.expander("View Top 100 Customers (RFM Table)"):
                st.dataframe(
                    rfm_df.head(100),
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "CustomerID": st.column_config.NumberColumn("Customer ID", format="%d"),
                        "Recency": st.column_config.NumberColumn("Recency (Days)", format="%d"),
                        "Frequency": st.column_config.NumberColumn("Frequency (Orders)", format="%d"),
                        "Monetary": st.column_config.NumberColumn("Monetary (£)", format="£%.2f"),
                    },
                )

    # --- Tab 4: ETL Summary ---
    with tab_etl:
        if not etl_summary:
            st.warning("ETL summary file not found. Click 'Re-run ETL Pipeline' in the sidebar.")
        else:
            e1, e2, e3, e4 = st.columns(4)
            e1.metric("Raw Records", f"{etl_summary['raw_records']:,}")
            e2.metric("Cleaned Records", f"{etl_summary['cleaned_records']:,}")
            e3.metric("Removed Records", f"{etl_summary['removed_records']:,}")
            e4.metric("Retention Rate", f"{etl_summary['retention_rate_pct']}%")

            breakdown = etl_summary.get("breakdown", {})
            breakdown_df = pd.DataFrame(
                [
                    {"Step": "Duplicate Records Removed", "RecordsRemoved": breakdown.get("duplicates_removed", 0)},
                    {"Step": "Missing Values Removed", "RecordsRemoved": breakdown.get("missing_values_removed", 0)},
                    {"Step": "Cancelled Invoices Removed", "RecordsRemoved": breakdown.get("cancelled_invoices_removed", 0)},
                    {"Step": "Invalid Quantity / UnitPrice Removed", "RecordsRemoved": breakdown.get("invalid_quantity_or_price_removed", 0)},
                    {"Step": "Invalid InvoiceDate Removed", "RecordsRemoved": breakdown.get("invalid_dates_removed", 0)},
                ]
            )

            fig_etl = px.bar(
                breakdown_df.sort_values("RecordsRemoved", ascending=True),
                x="RecordsRemoved",
                y="Step",
                orientation="h",
                title="Records Removed by ETL Cleaning Rule",
                labels={"RecordsRemoved": "Records Removed", "Step": "Cleaning Step"},
                color_discrete_sequence=["#1E3A8A"],
            )
            st.plotly_chart(_apply_blue_theme(fig_etl, height=340), width="stretch")
            st.dataframe(breakdown_df, width="stretch", hide_index=True)


if __name__ == "__main__":
    main()

