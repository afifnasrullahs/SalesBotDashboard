import io
import os
import re
from pathlib import Path
from typing import Dict, List

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

CSV_COLUMNS = [
    "submitted_at",
    "tanggal",
    "nama_sales",
    "outlet",
    "pic",
    "no_hp",
    "jam_in",
    "jam_out",
    "lokasi",
    "produk_ditawarkan",
    "status",
    "nilai_order",
    "detail_produk",
    "alasan_tidak_order",
    "next_action",
]


def format_rupiah(value: float) -> str:
    return f"Rp {value:,.0f}".replace(",", ".")


def normalize_status(value: str) -> str:
    cleaned = str(value).strip().lower()
    if cleaned in {"order", "ya", "yes"}:
        return "Order"
    if cleaned in {"tidak", "tidak order", "no", "belum"}:
        return "Tidak"
    return ""


def parse_number(value: str) -> float:
    raw = str(value).strip()
    if not raw:
        return 0.0

    raw = raw.replace("rp", "").replace(" ", "")
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(".", "").replace(",", ".")

    cleaned = re.sub(r"[^0-9.-]", "", raw)
    if not cleaned:
        return 0.0

    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def parse_datetime_flexible(series: pd.Series, dayfirst: bool = True) -> pd.Series:
    values = series.astype(str).str.strip().replace({"": pd.NA, "-": pd.NA})
    try:
        return pd.to_datetime(values, errors="coerce", format="mixed", dayfirst=dayfirst)
    except TypeError:
        return pd.to_datetime(values, errors="coerce", dayfirst=dayfirst)


def classify_reason(text: str) -> str:
    cleaned = str(text).strip().lower()
    if not cleaned:
        return "Tidak diisi"
    if "stok" in cleaned:
        return "Stok masih ada"
    if "harga" in cleaned or "mahal" in cleaned:
        return "Harga mahal"
    if "tidak laku" in cleaned or "kurang laku" in cleaned:
        return "Tidak laku"
    return "Lainnya"


def normalize_product_name(value: str) -> str:
    return re.sub(r"\s+", " ", str(value).strip())


def split_products(text: str) -> List[str]:
    cleaned = str(text).strip()
    if not cleaned:
        return []

    parts = re.split(r"[;,/]", cleaned)
    if len(parts) == 1:
        parts = re.split(r"\s{2,}", cleaned)

    products: List[str] = []
    for item in parts:
        token = normalize_product_name(item)
        if not token:
            continue
        token = re.sub(r"^\d+(?:[\.,]\d+)?\s*(x|dus|karton|box|pack|pcs|pak)?\s*", "", token, flags=re.IGNORECASE)
        token = normalize_product_name(token.strip(" -"))
        if token:
            products.append(token)

    return products


def parse_detail_products(text: str) -> List[Dict[str, object]]:
    cleaned = str(text).strip()
    if not cleaned:
        return []

    chunks = [chunk.strip() for chunk in cleaned.split(";") if chunk.strip()]
    records: List[Dict[str, object]] = []

    for chunk in chunks:
        parts = [part.strip() for part in chunk.split("|")]
        if len(parts) < 4:
            # Jika tidak lengkap, coba parse dari nama
            product_name = normalize_product_name(parts[0]) if parts else ""
            qty = 0.0
            kategori = ""
            harga = 0.0
            if len(parts) >= 3:
                qty = parse_number(parts[2])
            else:
                qty_match = re.match(
                    r"^(\d+(?:[\.,]\d+)?)\s*(x|dus|karton|box|pack|pcs|pak)?\s+(.+)$",
                    product_name,
                    flags=re.IGNORECASE,
                )
                if qty_match:
                    qty = parse_number(qty_match.group(1))
                    product_name = normalize_product_name(qty_match.group(3))
        else:
            product_name = normalize_product_name(parts[0])
            kategori = normalize_product_name(parts[1])
            qty = parse_number(parts[2])
            harga = parse_number(parts[3])

        if not product_name:
            continue

        records.append(
            {
                "product": product_name,
                "kategori": kategori,
                "qty": qty,
                "harga": harga,
            }
        )

    return records


def bucket_low_medium_high(values: pd.Series) -> pd.Series:
    if values.empty:
        return pd.Series(index=values.index, dtype="object")

    rank_pct = values.rank(method="first", pct=True)
    buckets = pd.cut(
        rank_pct,
        bins=[0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0],
        labels=["Low", "Medium", "High"],
        include_lowest=True,
    )
    return buckets.astype(str)


def prepare_dataframe(df_raw: pd.DataFrame) -> pd.DataFrame:
    df = df_raw.copy()

    if "alasan_tidak_order" not in df.columns and "jika_tidak_order" in df.columns:
        df.loc[:, "alasan_tidak_order"] = df["jika_tidak_order"]
    if "next_action" not in df.columns and "follow_up" in df.columns:
        df.loc[:, "next_action"] = df["follow_up"]

    for column in CSV_COLUMNS:
        if column not in df.columns:
            df.loc[:, column] = ""

    df = df.loc[:, CSV_COLUMNS].fillna("").copy()

    df.loc[:, "sales_norm"] = df["nama_sales"].astype(str).str.strip().replace("", "Unknown")
    df.loc[:, "outlet_norm"] = df["outlet"].astype(str).str.strip().replace("", "Unknown")
    df.loc[:, "status_norm"] = df["status"].apply(normalize_status)
    df.loc[:, "is_order"] = df["status_norm"].eq("Order")
    df.loc[:, "has_offering"] = df["produk_ditawarkan"].astype(str).str.strip().ne("")
    df.loc[:, "nilai_order_num"] = df["nilai_order"].apply(parse_number)
    df.loc[:, "next_action_clean"] = df["next_action"].astype(str).str.strip()

    df.loc[:, "submitted_at_dt"] = parse_datetime_flexible(df["submitted_at"], dayfirst=True)
    df.loc[:, "tanggal_dt"] = parse_datetime_flexible(df["tanggal"], dayfirst=True)
    df.loc[:, "effective_date"] = df["tanggal_dt"].fillna(df["submitted_at_dt"])

    return df


def load_data(path: Path) -> pd.DataFrame:
    df_raw = pd.read_csv(path, dtype=str).fillna("")
    return prepare_dataframe(df_raw)


def build_product_transactions(df: pd.DataFrame) -> pd.DataFrame:
    records: List[Dict[str, object]] = []

    for row_idx, row in df.iterrows():
        detail_items = parse_detail_products(row["detail_produk"])
        if detail_items:
            for item in detail_items:
                records.append(
                    {
                        "visit_id": row_idx,
                        "sales_norm": row["sales_norm"],
                        "outlet_norm": row["outlet_norm"],
                        "status_norm": row["status_norm"],
                        "is_order": bool(row["is_order"]),
                        "effective_date": row["effective_date"],
                        "product": item["product"],
                        "kategori": item["kategori"],
                        "qty": float(item["qty"]),
                        "harga": float(item["harga"]),
                        "source": "detail",
                    }
                )
        else:
            for product in split_products(row["produk_ditawarkan"]):
                records.append(
                    {
                        "visit_id": row_idx,
                        "sales_norm": row["sales_norm"],
                        "outlet_norm": row["outlet_norm"],
                        "status_norm": row["status_norm"],
                        "is_order": bool(row["is_order"]),
                        "effective_date": row["effective_date"],
                        "product": product,
                        "kategori": "",
                        "qty": 0.0,
                        "harga": 0.0,
                        "source": "offering",
                    }
                )

    if not records:
        return pd.DataFrame(
            columns=[
                "visit_id",
                "sales_norm",
                "outlet_norm",
                "status_norm",
                "is_order",
                "effective_date",
                "product",
                "kategori",
                "qty",
                "harga",
                "source",
            ]
        )
    return pd.DataFrame(records)


st.set_page_config(page_title="Sales Insight Dashboard", layout="wide")
st.title("Sales Insight Dashboard")
st.caption("Output data chatbot Telegram: CSV sebagai sumber utama, dan bisa diexport ke XLSX.")
COLOR_ORDER = "#2ca02c"
COLOR_WARNING = "#ff7f0e"
COLOR_DANGER = "#d62728"
COLOR_INFO = "#1f77b4"

st.markdown(
    """
    <style>
    .block-container {padding-top: 1.2rem; padding-bottom: 1.5rem;}
    [data-testid="stTabs"] [role="tablist"] {gap: 0.5rem;}
    [data-testid="stTabs"] [role="tab"] {padding: 0.5rem 0.8rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Konfigurasi")
    default_csv = os.getenv("CSV_FILE", "data_sales.csv")
    csv_path_input = st.text_input("Path CSV", value=default_csv)
    uploaded_file = st.file_uploader("Atau upload CSV", type=["csv"])

    st.subheader("Asumsi Target")
    target_bulanan = st.number_input("Target bulanan (Rp)", min_value=0.0, value=600_000_000.0, step=10_000_000.0)
    hari_kerja = st.number_input("Hari kerja per bulan", min_value=1, value=25, step=1)

if uploaded_file is not None:
    df_source = prepare_dataframe(pd.read_csv(uploaded_file, dtype=str).fillna(""))
else:
    csv_path = Path(csv_path_input).expanduser()
    if not csv_path.exists():
        st.error(f"File CSV tidak ditemukan: {csv_path}")
        st.stop()
    df_source = load_data(csv_path)

if df_source.empty:
    st.warning("Data kosong. Isi form lewat bot dulu.")
    st.stop()

with st.sidebar:
    st.subheader("Filter")
    date_series = df_source["effective_date"].dropna().dt.date
    selected_dates = None
    min_date = None
    max_date = None
    if not date_series.empty:
        min_date = date_series.min()
        max_date = date_series.max()
        selected_dates = st.date_input("Rentang tanggal", value=(min_date, max_date), min_value=min_date, max_value=max_date)

    sales_options = sorted(df_source["sales_norm"].dropna().unique().tolist())
    selected_sales = st.multiselect("Sales", options=sales_options, default=sales_options)

    status_option = st.selectbox("Status", options=["Semua", "Order", "Tidak"], index=0)
    preset_option = st.selectbox(
        "Quick Preset",
        options=["Manual", "Hari Ini", "7 Hari Terakhir", "Bulan Ini", "Task Urgent", "Sales Conversion Terendah"],
        index=0,
        help="Preset mempercepat analisis dengan mengatur filter otomatis.",
    )

filtered = df_source.copy()

if selected_dates is not None and isinstance(selected_dates, tuple) and len(selected_dates) == 2:
    start_date, end_date = selected_dates
    date_mask = filtered["effective_date"].dt.date.between(start_date, end_date, inclusive="both")
    filtered = filtered[date_mask]

if selected_sales:
    filtered = filtered[filtered["sales_norm"].isin(selected_sales)]

if status_option == "Order":
    filtered = filtered[filtered["status_norm"] == "Order"]
elif status_option == "Tidak":
    filtered = filtered[filtered["status_norm"] == "Tidak"]

if preset_option != "Manual" and min_date is not None and max_date is not None:
    today_date = pd.Timestamp.today().date()

    if preset_option == "Hari Ini":
        filtered = filtered[filtered["effective_date"].dt.date == today_date]
        st.caption("Preset aktif: Hari Ini")
    elif preset_option == "7 Hari Terakhir":
        start_7d = (pd.Timestamp(today_date) - pd.Timedelta(days=6)).date()
        filtered = filtered[filtered["effective_date"].dt.date.between(start_7d, today_date, inclusive="both")]
        st.caption("Preset aktif: 7 Hari Terakhir")
    elif preset_option == "Bulan Ini":
        filtered = filtered[
            (filtered["effective_date"].dt.month == today_date.month)
            & (filtered["effective_date"].dt.year == today_date.year)
        ]
        st.caption("Preset aktif: Bulan Ini")
    elif preset_option == "Task Urgent":
        temp_follow = filtered[filtered["next_action_clean"].ne("")].copy()
        if not temp_follow.empty:
            temp_follow.loc[:, "due_date"] = temp_follow["effective_date"].fillna(pd.Timestamp.today().normalize()) + pd.to_timedelta(3, unit="D")
            done_mask = temp_follow["next_action_clean"].astype(str).str.lower().str.contains(
                r"\b(done|selesai|closed|beres)\b",
                regex=True,
                na=False,
            )
            temp_follow = temp_follow[~done_mask]
            temp_follow = temp_follow[temp_follow["due_date"].dt.date <= today_date]
            filtered = temp_follow.copy()
        else:
            filtered = temp_follow.copy()
        st.caption("Preset aktif: Task Urgent")
    elif preset_option == "Sales Conversion Terendah":
        conv_df = (
            filtered.groupby("sales_norm")
            .agg(Kunjungan=("status_norm", "size"), Order=("is_order", "sum"))
            .reset_index()
        )
        if not conv_df.empty:
            conv_df.loc[:, "Conversion"] = (conv_df["Order"] / conv_df["Kunjungan"].where(conv_df["Kunjungan"].ne(0), 1) * 100).round(1)
            low_sales = conv_df.sort_values(["Conversion", "Kunjungan"], ascending=[True, False]).head(3)["sales_norm"].tolist()
            filtered = filtered[filtered["sales_norm"].isin(low_sales)]
        st.caption("Preset aktif: Sales Conversion Terendah")

if filtered.empty:
    st.warning("Tidak ada data untuk filter saat ini.")
    st.stop()

orders = filtered[filtered["is_order"]].copy()
total_kunjungan = len(filtered)
total_offering_visit = int(filtered["has_offering"].sum())
total_order_visit = int(filtered["is_order"].sum())
total_outlet = filtered["outlet_norm"].nunique()
total_outlet_order = orders["outlet_norm"].nunique()
total_revenue = float(filtered["nilai_order_num"].sum())

offering_rate = float((total_offering_visit / total_kunjungan) * 100) if total_kunjungan else 0.0
order_rate = float((total_order_visit / total_kunjungan) * 100) if total_kunjungan else 0.0
outlet_order_rate = float((total_outlet_order / total_outlet) * 100) if total_outlet else 0.0
avg_order_per_outlet = total_revenue / float(total_outlet_order) if total_outlet_order else 0.0

assumed_target_harian = target_bulanan / float(hari_kerja)
assumed_target_per_outlet = assumed_target_harian / float(total_kunjungan if total_kunjungan else 1)
period_days = max(1, filtered["effective_date"].dropna().dt.date.nunique())
target_period = assumed_target_harian * float(period_days)
achievement_pct = (total_revenue / target_period) * 100 if target_period else 0.0

sales_visits = filtered.groupby("sales_norm").size().rename("Kunjungan")
sales_order_visits = filtered.groupby("sales_norm")["is_order"].sum().rename("Order Visit")
sales_offering = filtered.groupby("sales_norm")["has_offering"].sum().rename("Offering")
sales_outlet_order = orders.groupby("sales_norm")["outlet_norm"].nunique().rename("Outlet Order")
sales_outlet_visit = filtered.groupby("sales_norm")["outlet_norm"].nunique().rename("Outlet Visit")
sales_avg_order = filtered.groupby("sales_norm")["nilai_order_num"].mean().rename("Avg Order")
sales_revenue = filtered.groupby("sales_norm")["nilai_order_num"].sum().rename("Revenue")

sales_df = (
    pd.concat(
        [
            sales_visits,
            sales_order_visits,
            sales_offering,
            sales_outlet_order,
            sales_outlet_visit,
            sales_avg_order,
            sales_revenue,
        ],
        axis=1,
    )
    .fillna(0)
    .reset_index()
    .rename(columns={"sales_norm": "Sales"})
)
sales_kunjungan_safe = sales_df["Kunjungan"].where(sales_df["Kunjungan"].ne(0), 1)
sales_outlet_safe = sales_df["Outlet Visit"].where(sales_df["Outlet Visit"].ne(0), 1)
active_sales_count = max(1, sales_df["Sales"].nunique())
target_harian_per_sales = assumed_target_harian / float(active_sales_count)
sales_df.loc[:, "Conversion Rate %"] = ((sales_df["Order Visit"] / sales_kunjungan_safe) * 100).round(1)
sales_df.loc[:, "Offering Rate %"] = ((sales_df["Offering"] / sales_kunjungan_safe) * 100).round(1)
sales_df.loc[:, "Avg Order / Outlet"] = (sales_df["Revenue"] / sales_outlet_safe).round(0)
sales_df.loc[:, "Avg Order"] = sales_df["Avg Order"].round(0)
sales_df.loc[:, "Target Harian"] = target_harian_per_sales
sales_df.loc[:, "Target Periode"] = sales_df["Target Harian"] * float(period_days)
sales_target_safe = sales_df["Target Periode"].where(sales_df["Target Periode"].ne(0), 1)
sales_df.loc[:, "Achievement %"] = ((sales_df["Revenue"] / sales_target_safe) * 100).round(1)

insight_df = sales_df[
    ["Sales", "Kunjungan", "Outlet Order", "Order Visit", "Conversion Rate %", "Revenue", "Achievement %"]
].sort_values("Revenue", ascending=False)

revenue_rank_df = sales_df.sort_values("Revenue", ascending=False).head(10)
fig_revenue = px.bar(
    revenue_rank_df,
    x="Sales",
    y="Revenue",
    title="Revenue per Sales",
    color="Revenue",
    color_continuous_scale="Greens",
)

daily_perf_df = (
    filtered.groupby(filtered["effective_date"].dt.date)
    .agg(Revenue=("nilai_order_num", "sum"), Kunjungan=("status_norm", "size"), Order=("is_order", "sum"))
    .reset_index()
    .rename(columns={"effective_date": "Tanggal"})
    .sort_values("Tanggal")
)
fig_tren = go.Figure()
fig_tren.add_trace(go.Scatter(x=daily_perf_df["Tanggal"], y=daily_perf_df["Revenue"], mode="lines+markers", name="Revenue"))
fig_tren.add_trace(go.Bar(x=daily_perf_df["Tanggal"], y=daily_perf_df["Order"], name="Order", marker_color=COLOR_ORDER, opacity=0.45))
fig_tren.update_layout(title="Tren Harian Revenue dan Order", barmode="overlay")

funnel_df = pd.DataFrame({"Tahap": ["Kunjungan", "Offering", "Order"], "Jumlah": [total_kunjungan, total_offering_visit, total_order_visit]})
fig_funnel = px.funnel(funnel_df, x="Jumlah", y="Tahap", title="Sales Funnel")

fig_kunjungan = px.bar(
    sales_df.sort_values("Kunjungan", ascending=False),
    x="Sales",
    y="Kunjungan",
    color="Conversion Rate %",
    color_continuous_scale="Blues",
    title="Kunjungan dan Conversion Rate per Sales",
)

loyal_threshold = 2
outlet_visit = filtered.groupby("outlet_norm").size().rename("Kunjungan")
outlet_order_count = orders.groupby("outlet_norm").size().rename("Order Count")
outlet_revenue = orders.groupby("outlet_norm")["nilai_order_num"].sum().rename("Total Order")
outlet_summary = pd.concat([outlet_visit, outlet_order_count, outlet_revenue], axis=1).fillna(0).reset_index()
outlet_summary = outlet_summary.rename(columns={"outlet_norm": "Outlet"})
outlet_summary.loc[:, "Potential"] = bucket_low_medium_high(outlet_summary["Total Order"])

loyal_count = int((outlet_summary["Order Count"] >= loyal_threshold).sum())
non_loyal_count = int(max(0, len(outlet_summary) - loyal_count))
fig_pie_outlet = px.pie(
    pd.DataFrame({"Status": ["Loyal", "Belum Loyal"], "Jumlah": [loyal_count, non_loyal_count]}),
    names="Status",
    values="Jumlah",
    title="Outlet Loyal vs Belum Loyal",
    color="Status",
    color_discrete_map={"Loyal": COLOR_ORDER, "Belum Loyal": COLOR_WARNING},
)

fig_potential = px.bar(
    outlet_summary["Potential"].value_counts().rename_axis("Potential").reset_index(name="Jumlah"),
    x="Potential",
    y="Jumlah",
    color="Potential",
    title="Pemetaan Potensi Outlet",
    color_discrete_map={"High": COLOR_ORDER, "Medium": COLOR_WARNING, "Low": COLOR_DANGER},
)

repeat_status_df = outlet_summary[["Outlet", "Order Count"]].copy()
repeat_status_df.loc[:, "Repeat Status"] = "No Order"
repeat_status_df.loc[repeat_status_df["Order Count"] == 1, "Repeat Status"] = "Non-Repeat"
repeat_status_df.loc[repeat_status_df["Order Count"] > 1, "Repeat Status"] = "Repeat"
fig_donut = px.pie(
    repeat_status_df["Repeat Status"].value_counts().rename_axis("Status").reset_index(name="Jumlah"),
    names="Status",
    values="Jumlah",
    hole=0.45,
    title="Repeat Order Behavior per Outlet",
    color="Status",
    color_discrete_map={"Repeat": COLOR_ORDER, "Non-Repeat": COLOR_INFO, "No Order": COLOR_DANGER},
)

product_tx_df = build_product_transactions(filtered)
top_product_df = pd.DataFrame(columns=["Produk", "Total Qty", "Transaksi"])
distribution_df = pd.DataFrame(columns=["Produk", "Jumlah Outlet", "Coverage %"])
repeat_product_df = pd.DataFrame(columns=["Produk", "Repeat_Outlet", "Non_Repeat_Outlet", "Repeat %", "Non-Repeat %"])
fig_top_sku = go.Figure()
fig_dist = go.Figure()
fig_repeat_product = go.Figure()

if not product_tx_df.empty:
    product_qty_df = (
        product_tx_df.groupby("product")
        .agg(Total_Qty=("qty", "sum"), Transaksi=("visit_id", "nunique"))
        .reset_index()
        .rename(columns={"product": "Produk", "Total_Qty": "Total Qty"})
    )
    product_qty_df.loc[:, "Total Qty"] = product_qty_df["Total Qty"].round(2)
    top_product_df = product_qty_df.sort_values(["Total Qty", "Transaksi"], ascending=[False, False]).head(10)
    fig_top_sku = px.bar(
        top_product_df.sort_values("Total Qty", ascending=True),
        x="Total Qty",
        y="Produk",
        orientation="h",
        title="Top SKU berdasarkan Qty",
        color="Total Qty",
        color_continuous_scale="Greens",
    )

    detail_tx_df = product_tx_df[(product_tx_df["source"] == "detail") & (product_tx_df["qty"] > 0)].copy()
    if not detail_tx_df.empty:
        distribution_df = (
            detail_tx_df.groupby("product")["outlet_norm"]
            .nunique()
            .reset_index(name="Jumlah Outlet")
            .rename(columns={"product": "Produk"})
        )
        distribution_df.loc[:, "Coverage %"] = (
            distribution_df["Jumlah Outlet"] / float(total_outlet if total_outlet else 1) * 100
        ).round(1)
        fig_dist = px.bar(
            distribution_df.sort_values("Jumlah Outlet", ascending=False).head(10),
            x="Produk",
            y="Jumlah Outlet",
            color="Coverage %",
            color_continuous_scale="Oranges",
            title="Distribution Gap Produk",
        )

        product_outlet_tx = detail_tx_df.groupby(["product", "outlet_norm"])["visit_id"].nunique().reset_index(name="Transaksi")
        repeat_product_df = (
            product_outlet_tx.groupby("product")
            .agg(
                Repeat_Outlet=("Transaksi", lambda x: int((x > 1).sum())),
                Non_Repeat_Outlet=("Transaksi", lambda x: int((x == 1).sum())),
            )
            .reset_index()
            .rename(columns={"product": "Produk"})
        )
        repeat_total = repeat_product_df["Repeat_Outlet"] + repeat_product_df["Non_Repeat_Outlet"]
        repeat_base = repeat_total.where(repeat_total.ne(0), 1)
        repeat_product_df.loc[:, "Repeat %"] = (repeat_product_df["Repeat_Outlet"] / repeat_base * 100).round(1)
        repeat_product_df.loc[:, "Non-Repeat %"] = (repeat_product_df["Non_Repeat_Outlet"] / repeat_base * 100).round(1)

        repeat_chart_df = repeat_product_df.sort_values("Repeat %", ascending=False).head(10)
        fig_repeat_product = go.Figure(
            data=[
                go.Bar(x=repeat_chart_df["Produk"], y=repeat_chart_df["Repeat_Outlet"], name="Repeat", marker_color=COLOR_ORDER),
                go.Bar(x=repeat_chart_df["Produk"], y=repeat_chart_df["Non_Repeat_Outlet"], name="Non-Repeat", marker_color=COLOR_WARNING),
            ]
        )
        fig_repeat_product.update_layout(
            barmode="stack",
            title="Repeat Order per Produk",
            xaxis_title="Produk",
            yaxis_title="Jumlah Outlet",
        )

non_order_df = filtered[filtered["status_norm"] == "Tidak"].copy()
reason_df = pd.DataFrame(columns=["Alasan", "Jumlah", "Persentase %"])
fig_reason = go.Figure()
if not non_order_df.empty:
    reason_series = non_order_df["alasan_tidak_order"].astype(str).apply(classify_reason)
    reason_df = reason_series.value_counts().rename_axis("Alasan").reset_index(name="Jumlah")
    reason_df.loc[:, "Persentase %"] = (reason_df["Jumlah"] / reason_df["Jumlah"].sum() * 100).round(1)
    fig_reason = px.pie(
        reason_df,
        values="Jumlah",
        names="Alasan",
        title="Alasan Tidak Order",
        color="Alasan",
        color_discrete_map={
            "Stok masih ada": COLOR_WARNING,
            "Harga mahal": COLOR_DANGER,
            "Tidak laku": COLOR_DANGER,
            "Tidak diisi": "#9e9e9e",
            "Lainnya": COLOR_INFO,
        },
    )

follow_up_df = filtered[filtered["next_action_clean"].ne("")].copy()
follow_up_offset_days = 3
follow_up_tasks = pd.DataFrame(
    columns=["Tanggal Aktivitas", "Sales", "Outlet", "Status Order", "Rencana Follow Up", "Due Date", "Task Status"]
)
pending_task = 0
overdue_task = 0
done_task = 0
due_today_task = 0
if not follow_up_df.empty:
    follow_up_tasks = follow_up_df[
        ["effective_date", "sales_norm", "outlet_norm", "status_norm", "next_action_clean"]
    ].copy()
    follow_up_tasks = follow_up_tasks.rename(
        columns={
            "effective_date": "Tanggal Aktivitas",
            "sales_norm": "Sales",
            "outlet_norm": "Outlet",
            "status_norm": "Status Order",
            "next_action_clean": "Rencana Follow Up",
        }
    )
    today = pd.Timestamp.today().normalize()
    follow_up_tasks.loc[:, "Tanggal Dasar"] = follow_up_tasks["Tanggal Aktivitas"].fillna(today)
    follow_up_tasks.loc[:, "Due Date"] = follow_up_tasks["Tanggal Dasar"] + pd.to_timedelta(follow_up_offset_days, unit="D")
    follow_up_tasks.loc[:, "Task Status"] = "Pending"
    done_mask = follow_up_tasks["Rencana Follow Up"].astype(str).str.lower().str.contains(r"\b(done|selesai|closed|beres)\b", regex=True, na=False)
    follow_up_tasks.loc[done_mask, "Task Status"] = "Done"
    pending_mask = follow_up_tasks["Task Status"] == "Pending"
    follow_up_tasks.loc[pending_mask & (follow_up_tasks["Due Date"] < today), "Task Status"] = "Overdue"
    follow_up_tasks.loc[pending_mask & (follow_up_tasks["Due Date"] == today), "Task Status"] = "Due Today"
    done_task = int((follow_up_tasks["Task Status"] == "Done").sum())
    due_today_task = int((follow_up_tasks["Task Status"] == "Due Today").sum())
    pending_task = int((follow_up_tasks["Task Status"] == "Pending").sum())
    overdue_task = int((follow_up_tasks["Task Status"] == "Overdue").sum())
    follow_up_tasks.loc[:, "Priority Rank"] = follow_up_tasks["Task Status"].map(
        {"Overdue": 0, "Due Today": 1, "Pending": 2, "Done": 3}
    ).fillna(9)
    follow_up_tasks = follow_up_tasks.sort_values(
        ["Priority Rank", "Due Date", "Tanggal Aktivitas"],
        ascending=[True, True, False],
    ).drop(columns=["Tanggal Dasar", "Priority Rank"])
    follow_up_tasks.loc[:, "Tanggal Aktivitas"] = pd.to_datetime(follow_up_tasks["Tanggal Aktivitas"], errors="coerce").dt.date
    follow_up_tasks.loc[:, "Due Date"] = pd.to_datetime(follow_up_tasks["Due Date"], errors="coerce").dt.date

# ==========================================
# 1. ROW 1: KPI SUMMARY (Executive View)
# ==========================================
st.markdown("### 📊 Executive Summary")
kpi_row1 = st.columns(5)
kpi_row1[0].metric("Total Visit", f"{total_kunjungan}")
kpi_row1[1].metric("Total Order", f"{total_order_visit}")
kpi_row1[2].metric("Conv. Rate", f"{order_rate:.1f}%")
kpi_row1[3].metric("Revenue", format_rupiah(total_revenue))
kpi_row1[4].metric("Avg/Outlet", format_rupiah(avg_order_per_outlet))

st.info(f"**Achievement Periode:** {achievement_pct:.1f}% dari target proporsional.")
best_sales = sales_df.loc[sales_df["Revenue"].idxmax(), "Sales"] if not sales_df.empty else "N/A"
st.success(f"🏆 **Top Performer:** {best_sales} dengan revenue tertinggi periode ini.")
if achievement_pct < 80:
    st.warning("Performa revenue masih di bawah target sehat (80%). Prioritaskan outlet high-potential dengan status belum order.")
elif achievement_pct < 100:
    st.info("Performa mendekati target. Fokuskan dorongan closing pada sales dengan conversion rate terendah.")
else:
    st.success("Target periode sudah tercapai. Optimalkan repeat order dan perluas distribusi produk unggulan.")
st.divider()

# ==========================================
# PRIORITAS HARI INI (Quick Decision Panel)
# ==========================================
st.markdown("### ⚡ Insight Prioritas Hari Ini")
priority_col_1, priority_col_2, priority_col_3 = st.columns(3)

with priority_col_1:
    st.markdown("**🏪 Top 5 Outlet Prioritas**")
    outlet_priority_df = outlet_summary[outlet_summary["Order Count"] == 0].copy()
    if outlet_priority_df.empty:
        st.success("Semua outlet dalam filter sudah pernah order.")
    else:
        outlet_priority_df = outlet_priority_df.sort_values(
            ["Potential", "Kunjungan"],
            ascending=[False, False],
        ).head(5)
        st.dataframe(
            outlet_priority_df[["Outlet", "Kunjungan", "Potential"]],
            use_container_width=True,
            hide_index=True,
        )

with priority_col_2:
    st.markdown("**📝 Top 5 Task Urgent**")
    urgent_task_df = pd.DataFrame(columns=["Sales", "Outlet", "Due Date", "Task Status"])
    if not follow_up_tasks.empty:
        urgent_task_df = follow_up_tasks[follow_up_tasks["Task Status"].isin(["Overdue", "Due Today"])].head(5)
    if urgent_task_df.empty:
        st.success("Tidak ada task urgent saat ini.")
    else:
        st.dataframe(
            urgent_task_df[["Sales", "Outlet", "Due Date", "Task Status"]],
            use_container_width=True,
            hide_index=True,
        )

with priority_col_3:
    st.markdown("**🏃‍♂️ Top 3 Sales Action**")
    low_conversion_actions = sales_df.sort_values(["Conversion Rate %", "Revenue"], ascending=[True, False]).head(3)
    action_lines: List[str] = []
    for _, row in low_conversion_actions.iterrows():
        action_lines.append(
            f"- `{row['Sales']}`: conversion `{row['Conversion Rate %']:.1f}%`, fokus closing outlet high-potential."
        )
    if action_lines:
        st.markdown("\n".join(action_lines))
    else:
        st.info("Data sales belum cukup untuk rekomendasi aksi.")

st.divider()

# ==========================================
# 2. DATA STORYTELLING FLOW (Tabs)
# ==========================================
tab1, tab2, tab3, tab4 = st.tabs(["🏃‍♂️ Kinerja Sales", "🏪 Analisis Outlet", "📦 Kinerja Produk", "📝 Action & Insight"])

with tab1:
    st.markdown("#### Insight Otomatis")
    if not sales_df.empty:
        top_conversion_row = sales_df.sort_values("Conversion Rate %", ascending=False).iloc[0]
        low_conversion_row = sales_df.sort_values("Conversion Rate %", ascending=True).iloc[0]
        st.markdown(
            f"- **Top konversi:** `{top_conversion_row['Sales']}` ({top_conversion_row['Conversion Rate %']:.1f}%)\n"
            f"- **Perlu coaching:** `{low_conversion_row['Sales']}` ({low_conversion_row['Conversion Rate %']:.1f}%)\n"
            f"- **Gap funnel:** dari `{total_kunjungan}` kunjungan, hanya `{total_order_visit}` menjadi order ({order_rate:.1f}%)."
        )
    col1, col2 = st.columns([2, 1])
    with col1:
        st.plotly_chart(fig_revenue, use_container_width=True)
        st.plotly_chart(fig_tren, use_container_width=True)
    with col2:
        st.plotly_chart(fig_funnel, use_container_width=True)
        st.plotly_chart(fig_kunjungan, use_container_width=True)
    with st.expander("🔍 Detail Tabel Performa Sales"):
        st.dataframe(insight_df, use_container_width=True)

with tab2:
    st.markdown("#### Insight Otomatis")
    no_order_outlet_df = outlet_summary[outlet_summary["Order Count"] == 0].sort_values("Kunjungan", ascending=False).head(3)
    high_potential_count = int((outlet_summary["Potential"] == "High").sum())
    if no_order_outlet_df.empty:
        st.markdown(f"- **Coverage outlet membaik:** tidak ada outlet tanpa order dalam filter ini.\n- **Outlet High Potential:** `{high_potential_count}` outlet.")
    else:
        top_no_order_outlet = ", ".join(no_order_outlet_df["Outlet"].astype(str).tolist())
        st.markdown(
            f"- **Outlet prioritas follow-up (belum order):** {top_no_order_outlet}\n"
            f"- **Outlet High Potential:** `{high_potential_count}` outlet.\n"
            f"- **Loyal outlet:** `{loyal_count}` dari `{len(outlet_summary)}` outlet."
        )
    col_out1, col_out2 = st.columns(2)
    with col_out1:
        st.plotly_chart(fig_pie_outlet, use_container_width=True)
    with col_out2:
        st.plotly_chart(fig_potential, use_container_width=True)
    st.plotly_chart(fig_donut, use_container_width=True)
    with st.expander("🔍 Detail Tabel Outlet"):
        st.dataframe(outlet_summary.sort_values("Total Order", ascending=False), use_container_width=True)

with tab3:
    if product_tx_df.empty:
        st.info("Data produk belum cukup untuk dianalisis.")
    else:
        st.markdown("#### Insight Otomatis")
        top_sku_name = top_product_df.iloc[0]["Produk"] if not top_product_df.empty else "-"
        top_sku_qty = top_product_df.iloc[0]["Total Qty"] if not top_product_df.empty else 0
        low_coverage = (
            distribution_df.sort_values("Coverage %", ascending=True).head(3)["Produk"].tolist()
            if not distribution_df.empty
            else []
        )
        st.markdown(
            f"- **Produk bintang:** `{top_sku_name}` (qty `{top_sku_qty}`)\n"
            f"- **Gap distribusi tertinggi:** {', '.join(low_coverage) if low_coverage else 'Belum cukup data detail produk'}\n"
            f"- **Fokus aksi:** bundling SKU bintang ke outlet dengan repeat rendah."
        )
        col_prod1, col_prod2 = st.columns(2)
        with col_prod1:
            st.plotly_chart(fig_top_sku, use_container_width=True)
        with col_prod2:
            st.plotly_chart(fig_dist, use_container_width=True)
        st.plotly_chart(fig_repeat_product, use_container_width=True)
        with st.expander("🔍 Detail Tabel Produk"):
            st.dataframe(top_product_df, use_container_width=True)
            if not distribution_df.empty:
                st.dataframe(distribution_df.sort_values("Coverage %", ascending=False), use_container_width=True)
            if not repeat_product_df.empty:
                st.dataframe(repeat_product_df.sort_values("Repeat %", ascending=False), use_container_width=True)

with tab4:
    col_eval1, col_eval2 = st.columns([1, 1])
    with col_eval1:
        if non_order_df.empty:
            st.info("Tidak ada data alasan tidak order pada filter saat ini.")
        else:
            st.plotly_chart(fig_reason, use_container_width=True)
    with col_eval2:
        st.markdown("### 🔔 Follow-up Summary")
        sum_col_1, sum_col_2, sum_col_3, sum_col_4 = st.columns(4)
        sum_col_1.metric("Overdue", overdue_task)
        sum_col_2.metric("Due Today", due_today_task)
        sum_col_3.metric("Pending", pending_task)
        sum_col_4.metric("Done", done_task)
        st.metric("Urgent Tasks", overdue_task + due_today_task, delta=f"{pending_task} backlog", delta_color="inverse")
        if overdue_task > 0:
            st.warning("Ada task overdue. Prioritaskan penyelesaian hari ini.")
        elif due_today_task > 0:
            st.info("Ada task yang jatuh tempo hari ini.")
        else:
            st.success("Tidak ada task kritis (overdue/due today).")
    st.markdown("### 📋 Next Action Tracking Table")
    if follow_up_tasks.empty:
        st.info("Belum ada data next_action pada filter saat ini.")
    else:
        def highlight_task_status(row: pd.Series) -> List[str]:
            styles = [""] * len(row)
            if "Task Status" not in row.index:
                return styles
            status = str(row["Task Status"]).strip()
            status_idx = row.index.get_loc("Task Status")
            if status == "Overdue":
                styles[status_idx] = f"background-color: {COLOR_DANGER}; color: white; font-weight: 600;"
            elif status == "Due Today":
                styles[status_idx] = f"background-color: {COLOR_WARNING}; color: black; font-weight: 600;"
            elif status == "Done":
                styles[status_idx] = f"background-color: {COLOR_ORDER}; color: white; font-weight: 600;"
            elif status == "Pending":
                styles[status_idx] = "background-color: #f2f2f2; color: #333333;"
            return styles

        st.dataframe(
            follow_up_tasks.style.apply(highlight_task_status, axis=1),
            use_container_width=True,
        )

st.subheader("Export Data")
excel_buffer = io.BytesIO()
export_df = filtered.drop(columns=[col for col in ["submitted_at_dt", "tanggal_dt", "effective_date"] if col in filtered.columns]).copy()
export_df.to_excel(excel_buffer, index=False)
excel_buffer.seek(0)
st.download_button(
    label="Download XLSX dari data terfilter",
    data=excel_buffer.getvalue(),
    file_name="sales_dashboard_export.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)
