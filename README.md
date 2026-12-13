# RetailPulse – Retail Sales and Customer Analytics Dashboard

**Live App:** [RetailPulse on Streamlit](https://retail-pulse-1.streamlit.app/)

## Project Overview
RetailPulse is a minimal data analytics capstone project built on the official UCI Online Retail dataset (`data/raw/Online Retail.xlsx`). It ingests and cleans raw retail transactions using Pandas, stores the cleaned records in a local DuckDB database (`fact_sales` table), runs SQL analytics and rule-based RFM customer segmentation, and presents insights in a Streamlit + Plotly dashboard.

## Technologies Used
- Python
- Pandas (with `openpyxl` for Excel ingestion)
- DuckDB & SQL
- Streamlit
- Plotly

## How to Run the Project (Windows)
1. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
2. Run the ETL pipeline to clean the dataset and populate DuckDB:
   ```powershell
   python etl.py
   ```
3. Launch the Streamlit dashboard:
   ```powershell
   streamlit run app.py
   ```

## Main Features
- **Data Ingestion & Validation**: Loads `data/raw/Online Retail.xlsx` and handles missing or invalid files.
- **ETL Pipeline**: Removes duplicates, missing values, cancelled invoices, and invalid quantities/prices; parses dates; computes `Revenue = Quantity * UnitPrice`; and summarizes raw, cleaned, and removed counts.
- **DuckDB Persistence & SQL Queries**: Stores cleaned data in a single `fact_sales` table and queries total revenue, total orders, monthly revenue, top 10 products, and country-wise sales.
- **RFM Customer Analysis**: Computes Recency, Frequency, and Monetary metrics with transparent rule-based customer segments.
- **Interactive Dashboard**: Blue-and-white Streamlit + Plotly interface with KPI cards, sales charts, customer segmentation, and ETL summary.

