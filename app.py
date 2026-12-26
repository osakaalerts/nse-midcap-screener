import streamlit as st
import pandas as pd
import yfinance as yf
import plotly.express as px
from supabase import create_client

st.set_page_config(page_title="NSE Midcap Swing Screener", layout="wide")

# --- CUSTOM CSS FOR MODERN TRADING TERMINAL LOOK ---
st.markdown("""
<style>
    /* Subtle background and tighter padding */
    .stApp {
        background-color: #F4F6F9;
    }
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2rem;
    }

    /* Signal Card Styling */
    .signal-card {
        background: #FFFFFF;
        border-radius: 12px;
        padding: 16px 18px;
        margin-bottom: 16px;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06);
        border: 1px solid #E2E8F0;
        border-top: 4px solid #6366F1;
        transition: transform 0.15s ease, box-shadow 0.15s ease;
    }
    .signal-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 14px rgba(15, 23, 42, 0.10);
    }

    /* Header row: Ticker + Strategy Badge */
    .card-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 8px;
        margin-bottom: 4px;
    }
    .stock-ticker {
        font-size: 20px;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.02em;
    }
    .strategy-badge {
        font-size: 11px;
        font-weight: 700;
        padding: 4px 10px;
        border-radius: 999px;
        text-transform: uppercase;
        letter-spacing: 0.03em;
        white-space: nowrap;
    }

    /* Company Name & Sector (same color family as ticker, smaller size) */
    .stock-meta {
        font-size: 12.5px;
        color: #475569;
        margin-bottom: 14px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    /* 3-Column Price Grid (Prevents truncation on high-priced stocks like MRF) */
    .price-grid {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
        padding: 10px 12px;
        background-color: #F8FAFC;
        border-radius: 8px;
        border: 1px solid #E2E8F0;
        margin-bottom: 12px;
    }
    .price-box {
        display: flex;
        flex-direction: column;
    }
    .price-label {
        font-size: 10.5px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        margin-bottom: 3px;
    }
    .price-value {
        font-size: 14.5px;
        font-weight: 700;
        font-variant-numeric: tabular-nums;
        white-space: nowrap;
    }

    /* Color coding for Entry, Stop-Loss, Target */
    .entry-label, .entry-value { color: #1E40AF; }   /* Royal Blue */
    .stop-label, .stop-value   { color: #DC2626; }   /* Crimson Red */
    .target-label, .target-value { color: #059669; } /* Emerald Green */

    /* Footer Metadata */
    .card-footer {
        display: flex;
        justify-content: space-between;
        font-size: 11px;
        color: #64748B;
        font-weight: 500;
    }
</style>
""", unsafe_allow_html=True)

# Strategy Color Themes (Top border, badge background, badge text)
STRATEGY_COLORS = {
    "EMA Pullback": {"accent": "#4F46E5", "bg": "#EEF2FF", "text": "#3730A3"},  # Indigo
    "Bullish Flag": {"accent": "#D97706", "bg": "#FEF3C7", "text": "#92400E"},  # Amber
    "Breakout":     {"accent": "#059669", "bg": "#ECFDF5", "text": "#065F46"},  # Emerald
}
DEFAULT_COLOR = {"accent": "#475569", "bg": "#F1F5F9", "text": "#334155"}

# Read-only connection using Streamlit Secrets
@st.cache_resource
def init_supabase():
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_ANON_KEY"])

supabase = init_supabase()

@st.cache_data(ttl=300)
def load_signals():
    res = supabase.table("signals_log").select("*").order("signal_date", desc=True).execute()
    return pd.DataFrame(res.data or [])

@st.cache_data(ttl=900)
def get_market_regime():
    try:
        df = yf.download("^NSEI", period="3mo", interval="1d", progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        close = df["Close"]
        ema20 = close.ewm(span=20, adjust=False).mean()
        latest_c, latest_e = float(close.iloc[-1]), float(ema20.iloc[-1])
        status = "BULLISH (> 20 EMA)" if latest_c > latest_e else "BEARISH (< 20 EMA)"
        return status, latest_c, latest_c > latest_e
    except Exception:
        return "UNKNOWN", 0.0, True

# --- TOP GLOBAL BAR ---
st.title("NSE Midcap Swing Screener")
regime_text, nifty_val, is_bullish = get_market_regime()
df = load_signals()

kpi1, kpi2, kpi3, kpi4 = st.columns(4)
kpi1.metric("Nifty 50 Regime", f"{nifty_val:,.1f}" if nifty_val else "—", regime_text,
            delta_color="normal" if is_bullish else "inverse")

if not df.empty:
    closed = df[df["status"] != "OPEN"]
    wins = closed[closed["status"] == "TARGET_HIT"]
    win_rate = (len(wins) / len(closed) * 100) if len(closed) > 0 else 0.0
    avg_ret = closed["return_pct"].mean() if len(closed) > 0 else 0.0
    open_count = len(df[df["status"] == "OPEN"])
else:
    win_rate, avg_ret, open_count = 0.0, 0.0, 0

kpi2.metric("Active Open Calls", open_count)
kpi3.metric("Historical Win Rate", f"{win_rate:.1f}%")
kpi4.metric("Avg Closed Return", f"{avg_ret:+.2f}%")

st.divider()

# --- TABS ---
tab1, tab2 = st.tabs(["Live Signal Screener", "Historical Performance Log"])

with tab1:
    if df.empty or df[df["status"] == "OPEN"].empty:
        st.info("No active OPEN signals yet. Run the daily scanner workflow in GitHub Actions to populate calls.")
    else:
        open_df = df[df["status"] == "OPEN"].copy()
        f1, f2, f3 = st.columns([1.2, 1.5, 1])
        tf_filter = f1.selectbox("Timeframe", ["All", "1-5D", "1-4W"])
        strat_filter = f2.multiselect("Strategy", sorted(open_df["strategy"].unique().tolist()))
        view_mode = f3.radio("View Mode", ["Card Grid", "Table View"], horizontal=True)

        if tf_filter != "All":
            open_df = open_df[open_df["timeframe"] == tf_filter]
        if strat_filter:
            open_df = open_df[open_df["strategy"].isin(strat_filter)]

        if view_mode == "Table View":
            display_cols = ["signal_date", "ticker", "company_name", "sector", "strategy",
                            "timeframe", "entry_price", "stop_loss", "target_price", "days_held"]
            st.dataframe(
                open_df[display_cols],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "entry_price": st.column_config.NumberColumn("Entry", format="₹%.2f"),
                    "stop_loss": st.column_config.NumberColumn("Stop-Loss", format="₹%.2f"),
                    "target_price": st.column_config.NumberColumn("Target", format="₹%.2f"),
                }
            )
        else:
            cols = st.columns(3)
            for idx, (_, row) in enumerate(open_df.iterrows()):
                ticker_clean = row["ticker"].replace(".NS", "")
                strat = row["strategy"]
                theme = STRATEGY_COLORS.get(strat, DEFAULT_COLOR)
                company = row.get("company_name") or ""
                sector = row.get("sector") or ""
                tf = row.get("timeframe") or ""

                card_html = f"""
                <div class="signal-card" style="border-top-color: {theme['accent']};">
                    <div class="card-header">
                        <span class="stock-ticker">{ticker_clean}</span>
                        <span class="strategy-badge" style="background:{theme['bg']}; color:{theme['text']};">{strat}</span>
                    </div>
                    <div class="stock-meta" title="{company} · {sector} · {tf}">
                        {company} · {sector} · <b>{tf}</b>
                    </div>
                    <div class="price-grid">
                        <div class="price-box">
                            <span class="price-label entry-label">Entry</span>
                            <span class="price-value entry-value">₹{row['entry_price']:,.2f}</span>
                        </div>
                        <div class="price-box">
                            <span class="price-label stop-label">Stop-Loss</span>
                            <span class="price-value stop-value">₹{row['stop_loss']:,.2f}</span>
                        </div>
                        <div class="price-box">
                            <span class="price-label target-label">Target</span>
                            <span class="price-value target-value">₹{row['target_price']:,.2f}</span>
                        </div>
                    </div>
                    <div class="card-footer">
                        <span>📅 {row['signal_date']}</span>
                        <span>R:R 1:{row['risk_reward']} · Held: {row['days_held']}d</span>
                    </div>
                </div>
                """
                with cols[idx % 3]:
                    st.markdown(card_html, unsafe_allow_html=True)

with tab2:
    if df.empty or df[df["status"] != "OPEN"].empty:
        st.info("Closed calls will appear here once active signals hit Target, Stop-Loss, or Time Exit.")
    else:
        closed_df = df[df["status"] != "OPEN"].copy()
        summary = closed_df.groupby("strategy").agg(
            Total_Calls=("id", "count"),
            Wins=("status", lambda s: (s == "TARGET_HIT").sum()),
            Avg_Return_Pct=("return_pct", "mean")
        ).reset_index()
        summary["Win_Rate_%"] = (summary["Wins"] / summary["Total_Calls"] * 100).round(1)
        st.subheader("Performance by Strategy")
        st.dataframe(summary, use_container_width=True, hide_index=True)

        fig = px.bar(
            summary,
            x="strategy",
            y="Win_Rate_%",
            text="Win_Rate_%",
            title="Win Rate % by Strategy",
            color="strategy",
            color_discrete_map={
                "EMA Pullback": "#4F46E5",
                "Bullish Flag": "#D97706",
                "Breakout": "#059669",
            }
        )
        st.plotly_chart(fig, use_container_width=True)

        st.subheader("Full Signal Ledger")
        st.dataframe(closed_df[[
            "signal_date", "ticker", "strategy", "timeframe",
            "entry_price", "stop_loss", "target_price",
            "status", "exit_date", "exit_price", "return_pct", "days_held"
        ]], use_container_width=True, hide_index=True)
