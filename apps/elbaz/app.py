import base64
from pathlib import Path

import streamlit as st
from databricks import sql
from databricks.sdk.core import Config
from databricks.sdk import WorkspaceClient
import pandas as pd
import plotly.express as px

DATA_TABLE = "databricks_demo.cc950y.techdev_elbaz"
LOGO_PATH = str(Path(__file__).with_name("att_globe.png"))
ELIGIBLE_CASH_GROUPS = (
    "Fixed Bid Cash",
    "T&M Cash",
    "Other Contractor Cash",
)
VENDOR_SEARCH_COLUMNS = (
    "Vndr_Name",
    "`Desc`",
    "Comment1",
    "Comment2",
    "PMT_Title",
)
GENIE_RESPONSE_INSTRUCTION = """RESPONSE STYLE:
- Answer concisely.
- Give the direct answer first.
- For simple questions, use no more than 1-3 sentences.
- Do not repeat the filters used unless the user specifically asks.
- Do not explain the methodology or SQL unless asked.
- For vendor spend questions, respond with one sentence in this format:
  "<Vendor> <Year> spend was $<amount>M."
- Round spend amounts to one decimal place in millions when appropriate.
- Do not add text before or after that sentence."""

st.set_page_config(
    page_title="TechDev",
    page_icon=LOGO_PATH,
    layout="wide",
)

st.markdown(
    """
    <style>
    .stApp {
        background-color: #F3F4F6;
        color: #1F2937;
        font-family: "Inter", "Segoe UI", sans-serif;
    }

    .stApp > header {
        background-color: transparent;
    }

    .main .block-container {
        padding: 1.5rem 2rem;
        max-width: 1440px;
    }

    [data-testid="stVerticalBlock"] {
        gap: 0.85rem;
    }

    h1, h2, h3 {
        color: #1F2937;
        letter-spacing: -0.02em;
    }

    h1 {
        font-weight: 700;
        margin-bottom: 0.75rem;
    }

    h2, h3 {
        color: #0057B8;
        font-weight: 650;
        margin-bottom: 0.35rem;
    }

    [data-testid="stSidebar"] {
        background-color: #FFFFFF;
        border-right: 1px solid #D9DEE5;
    }

    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] label {
        color: #1F2937;
    }

    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
        gap: 0.65rem;
    }

    [data-testid="stSelectbox"] [data-baseweb="select"] > div,
    [data-testid="stMultiSelect"] [data-baseweb="select"] > div {
        background-color: #FFFFFF;
        border-color: #D9DEE5;
        border-radius: 8px;
        min-height: 2.5rem;
        box-shadow: none;
    }

    [data-testid="stSelectbox"] label,
    [data-testid="stMultiSelect"] label {
        color: #6B7280;
        font-size: 0.8rem;
        font-weight: 600;
    }

    [data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #FFFFFF;
        border: 1px solid #D9DEE5;
        border-radius: 8px;
        padding: 1rem;
        box-shadow: 0 1px 3px rgba(31, 41, 55, 0.05);
    }

    [data-testid="stVerticalBlockBorderWrapper"] [data-testid="stPlotlyChart"] {
        background-color: transparent;
        border: 0;
        padding: 0;
        box-shadow: none;
    }

    [data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #D9DEE5;
        border-radius: 8px;
        padding: 0.85rem 1rem;
        box-shadow: 0 1px 3px rgba(31, 41, 55, 0.04);
    }

    [data-testid="stMetricLabel"] {
        color: #6B7280;
        font-size: 0.8rem;
        font-weight: 600;
    }

    [data-testid="stMetricValue"] {
        color: #0057B8;
        font-size: clamp(1.1rem, 1.5vw, 1.65rem);
        font-weight: 700;
        line-height: 1.2;
        overflow-wrap: anywhere;
    }

    [data-testid="stMetricDelta"] {
        color: #00A8E0;
        font-size: 0.8rem;
    }

    [data-testid="stPlotlyChart"] {
        background-color: #FFFFFF;
        border: 1px solid #D9DEE5;
        border-radius: 8px;
        padding: 0.6rem;
        box-shadow: 0 1px 3px rgba(31, 41, 55, 0.04);
    }

    [data-testid="stChatInput"] {
        border-color: #D9DEE5;
        border-radius: 8px;
    }

    hr {
        border-color: #D9DEE5;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def style_finance_chart(figure):
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#374151"),
        margin=dict(l=20, r=20, t=40, b=20),
        legend=dict(orientation="h"),
        showlegend=False,
    )
    figure.update_xaxes(
        showgrid=False,
        showline=False,
        zeroline=False,
        title=None,
    )
    figure.update_yaxes(
        showgrid=True,
        gridcolor="#E5E7EB",
        showline=False,
        zeroline=False,
        title=None,
    )
    return figure


def build_genie_prompt(question, dashboard_filters):
    active_filters = ", ".join(
        f"{name}={value}"
        for name, value in dashboard_filters.items()
        if value != "All"
    )
    if not active_filters:
        active_filters = "None (all dashboard filters are set to All)"

    cash_groups = ", ".join(ELIGIBLE_CASH_GROUPS)
    return f"""Answer the user's question using the dashboard's data context.
For financial amounts, use only `{DATA_TABLE}` and calculate spend as
SUM(TRY_CAST(AMOUNT AS DOUBLE)). Always filter PLAN_TYPE = 'ACTUALS'. When
Cash Group is All, include only these groups: {cash_groups}. For vendor
attribution, search case-insensitively for the vendor name in all five fields:
Vndr_Name, Desc, Comment1, Comment2, and PMT_Title. Do not rely only on
Vndr_Name; include rows where the name appears in any of these fields.
The dashboard filter labeled VP corresponds to the `LTM_1` column.
Apply these active dashboard filters, in addition to constraints in the
user's question:
{active_filters}
These filters replace any earlier dashboard-filter context in this conversation.

User question: {question}

{GENIE_RESPONSE_INSTRUCTION}"""


def build_vendor_match_clause(vendor):
    safe_vendor = vendor.strip().upper().replace("'", "''")
    field_matches = [
        f"UPPER(COALESCE({column}, '')) LIKE '%{safe_vendor}%'"
        for column in VENDOR_SEARCH_COLUMNS
    ]
    return "(" + " OR ".join(field_matches) + ")"


logo_data = base64.b64encode(Path(LOGO_PATH).read_bytes()).decode("ascii")
st.markdown(
    f"""
    <div style="display:flex; align-items:center; gap:0.5rem; width:100%; margin-bottom:0.75rem;">
        <h1 style="margin:0; font-size:clamp(1.6rem, 2.75vw, 2.75rem); line-height:1.2; font-weight:700; letter-spacing:-0.02em; color:#1F2937;">
            Elbaz Vendor Dashboard
        </h1>
        <img
            src="data:image/png;base64,{logo_data}"
            alt="AT&amp;T globe"
            style="width:50px; height:50px; object-fit:contain; flex:0 0 50px;"
        >
    </div>
    """,
    unsafe_allow_html=True,
)

cfg = Config()
st.sidebar.header("Filters")

selected_year = st.sidebar.selectbox(
    "Year", 
    ["All", 2023, 2024, 2025, 2026]
)

selected_cash_group = st.sidebar.selectbox(
    "Cash Group",
    ["All", *ELIGIBLE_CASH_GROUPS],
)

selected_cost_type = st.sidebar.selectbox(
    "Cost Type",
    [
        "All",
        "Maintenance",
        "Enhancing"
    ]
)

try:
    with sql.connect(
        server_hostname="adb-7405605232868969.9.azuredatabricks.net",
        http_path="/sql/1.0/warehouses/ac057f17ebf78619",
        credentials_provider=lambda: cfg.authenticate,
    ) as conn:

        filters = ["PLAN_TYPE = 'ACTUALS'"]

        if selected_year != "All":
            filters.append(f"year_num = '{selected_year}'")

        if selected_cash_group != "All":
            filters.append(
                f"Cash_Group___PRISM = '{selected_cash_group}'"
            )
        else:
            eligible_cash_groups = ", ".join(
                f"'{cash_group}'" for cash_group in ELIGIBLE_CASH_GROUPS
            )
            filters.append(
                f"Cash_Group___PRISM IN ({eligible_cash_groups})"
            )

        if selected_cost_type != "All":
            filters.append(
                f"COST_TYPE2 = '{selected_cost_type}'"
            )

        vp_query = f"""
        SELECT DISTINCT TRIM(CAST(LTM_1 AS STRING)) AS vp
        FROM {DATA_TABLE}
        WHERE {" AND ".join(filters)}
            AND LTM_1 IS NOT NULL
            AND TRIM(CAST(LTM_1 AS STRING)) <> ''
        ORDER BY vp
        """
        vp_options = pd.read_sql(vp_query, conn)["vp"].tolist()
        selected_vp = st.sidebar.selectbox("VP", ["All", *vp_options])

        selected_vendor = st.sidebar.text_input(
            "Vendor Name",
            placeholder="Search vendor name",
            help="Searches Vndr_Name, Desc, Comment1, Comment2, and PMT_Title.",
            key="vendor_name_filter",
        )
        selected_vendor = selected_vendor.strip()

        if selected_vp != "All":
            safe_vp = selected_vp.replace("'", "''")
            filters.append(
                f"TRIM(CAST(LTM_1 AS STRING)) = '{safe_vp}'"
            )

        if selected_vendor:
            filters.append(build_vendor_match_clause(selected_vendor))

        where_clause = "WHERE " + " AND ".join(filters)

        # Summary Metrics
        query = f"""
        SELECT
            COALESCE(SUM(TRY_CAST(AMOUNT AS DOUBLE)), 0) AS total_spend,
            COUNT(DISTINCT Vndr_Name) AS vendor_count,
            COUNT(DISTINCT CFAS_Project) AS project_count
        FROM {DATA_TABLE}
        {where_clause}
        """

        summary = pd.read_sql(query, conn)

        if selected_vendor:
            vendor_group = "'" + selected_vendor.replace("'", "''") + "'"
        else:
            vendor_group = (
                "COALESCE(NULLIF(TRIM(Vndr_Name), ''), "
                "'Unattributed / text reference')"
            )

        # Largest Vendor
        largest_vendor_query = f"""
        SELECT
            {vendor_group} AS Vndr_Name,
            SUM(TRY_CAST(AMOUNT AS DOUBLE)) AS spend
        FROM {DATA_TABLE}
        {where_clause}
        GROUP BY {vendor_group}
        ORDER BY spend DESC
        LIMIT 1
        """

        largest_vendor = pd.read_sql(largest_vendor_query, conn)

        # Executive KPI Row
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric(
                "Total Contractor Spend",
                f"${summary['total_spend'][0]:,.0f}"
            )

        with col2:
            st.metric(
                "Vendors",
                f"{summary['vendor_count'][0]:,.0f}"
            )

        with col3:
            st.metric(
                "Projects",
                f"{summary['project_count'][0]:,.0f}"
            )

        with col4:
            if not largest_vendor.empty:
                vendor_name = largest_vendor["Vndr_Name"].iloc[0]
                vendor_spend = largest_vendor["spend"].iloc[0]

                st.metric(
                    label="Largest Vendor",
                    value=vendor_name,
                    delta="${:,.0f} spend".format(vendor_spend),
                    delta_color="off"
                )
            else:
                st.metric(
                    label="Largest Vendor",
                    value="N/A"
                )

        # Vendor Chart
        vendor_query = f"""
        SELECT
            {vendor_group} AS Vndr_Name,
            SUM(TRY_CAST(AMOUNT AS DOUBLE)) AS spend
        FROM {DATA_TABLE}
        {where_clause}
        GROUP BY {vendor_group}
        ORDER BY spend DESC
        LIMIT 20
        """

        vendor_df = pd.read_sql(vendor_query, conn)

        # Spend by Cash Group
        cash_group_query = f"""
        SELECT
            Cash_Group___PRISM AS cash_group,
            SUM(TRY_CAST(AMOUNT AS DOUBLE)) AS spend
        FROM {DATA_TABLE}
        {where_clause}
        GROUP BY Cash_Group___PRISM
        ORDER BY spend DESC
        """

        cash_group_df = pd.read_sql(cash_group_query, conn)

        #Monthly Spend Trend
        monthly_query = f"""
        SELECT
            TO_DATE(
                CONCAT(CAST(DATA_YRMO_DT AS STRING), '01'),
                'yyyyMMdd'
            ) AS month,
            SUM(TRY_CAST(AMOUNT AS DOUBLE)) AS spend
        FROM {DATA_TABLE}
        {where_clause}
        GROUP BY month
        ORDER BY month
        """

        monthly_df = pd.read_sql(monthly_query, conn)

    monthly_df["month"] = (
        pd.to_datetime(monthly_df["month"])
        .dt.to_period("M")
        .dt.to_timestamp()
    )
    if selected_year != "All":
        months = pd.date_range(
            start=f"{selected_year}-01-01",
            periods=12,
            freq="MS",
        )
    elif not monthly_df.empty:
        months = pd.date_range(
            start=monthly_df["month"].min(),
            end=monthly_df["month"].max(),
            freq="MS",
        )
    else:
        months = pd.DatetimeIndex([])

    if len(months):
        monthly_df = (
            monthly_df.set_index("month")
            .reindex(months, fill_value=0)
            .rename_axis("month")
            .reset_index()
        )
    monthly_df["spend"] = monthly_df["spend"].fillna(0)

    chart_col1, chart_col2 = st.columns(2)

    with chart_col1:
        with st.container(border=True):
            st.subheader("Top Vendors")
            vendor_chart = px.bar(
                vendor_df,
                x="Vndr_Name",
                y="spend",
                color_discrete_sequence=["#0057B8"],
            )
            st.plotly_chart(
                style_finance_chart(vendor_chart),
                use_container_width=True,
                config={"displayModeBar": False},
            )

    with chart_col2:
        st.subheader("Spend by Cash Group")
        cash_group_chart = px.bar(
            cash_group_df,
            x="cash_group",
            y="spend",
            color_discrete_sequence=["#00A8E0"],
        )
        st.plotly_chart(
            style_finance_chart(cash_group_chart),
            use_container_width=True,
            config={"displayModeBar": False},
        )

    with st.container(border=True):
        st.subheader("Monthly Contractor Spend")

        monthly_chart = px.bar(
            monthly_df,
            x="month",
            y="spend",
            color_discrete_sequence=["#0057B8"],
        )
        monthly_chart.update_xaxes(
            type="date",
            tickmode="array",
            tickvals=months,
            ticktext=months.strftime(
                "%b" if selected_year != "All" else "%b\n%Y"
            ),
            tickfont=dict(size=10),
        )
        st.plotly_chart(
            style_finance_chart(monthly_chart),
            use_container_width=True,
            config={"displayModeBar": False},
        )
        
    # Genie Chat
    st.divider()
    with st.container(border=True):
        st.subheader("Ask Technology Development Agent")

        w = WorkspaceClient(config=cfg)
        space_id = "01f1bb78cc7c10cc904a40bf5e06223a"
        messages_key = "elbaz_genie_messages"

        st.session_state.setdefault("genie_conversation_id", None)
        st.session_state.setdefault(messages_key, [])

        if st.button("New conversation", key="new_genie_conversation"):
            st.session_state["genie_conversation_id"] = None
            st.session_state[messages_key] = []
            st.rerun()

        for message in st.session_state[messages_key]:
            with st.chat_message(message["role"]):
                st.write(message["content"])

        question = st.chat_input(
            "Ask a question about TechDev spend..."
        )

        if question:
            genie_prompt = build_genie_prompt(
                question,
                {
                    "Year": selected_year,
                    "Cash Group": selected_cash_group,
                    "Cost Type": selected_cost_type,
                    "VP": selected_vp,
                    "Vendor Name": selected_vendor,
                },
            )
            st.session_state[messages_key].append(
                {"role": "user", "content": question}
            )
            with st.chat_message("user"):
                st.write(question)

            with st.chat_message("assistant"):
                with st.spinner("Thinking..."):
                    conversation_id = st.session_state["genie_conversation_id"]
                    if conversation_id is None:
                        result = w.genie.start_conversation(
                            space_id=space_id,
                            content=genie_prompt,
                        ).result()
                        st.session_state[
                            "genie_conversation_id"
                        ] = result.conversation_id
                    else:
                        result = w.genie.create_message(
                            space_id=space_id,
                            conversation_id=conversation_id,
                            content=genie_prompt,
                        ).result()

                    response_text = "\n\n".join(
                        attachment.text.content
                        for attachment in result.attachments
                        if attachment.text
                    )
                    if response_text:
                        st.write(response_text)
                        st.session_state[messages_key].append(
                            {"role": "assistant", "content": response_text}
                        )

except Exception as e:
    st.error(str(e))
