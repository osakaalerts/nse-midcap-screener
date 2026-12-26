import streamlit as st
import pandas as pd
import yfinance as yf
import plotly.express as px
from supabase import create_client

st.set_page_config(page_title="NSE Midcap Swing Screener", layout="wide")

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
            st.dataframe(open_df[display_cols], use_container_width=True, hide_index=True)
        else:
            cols = st.columns(3)
            for idx, (_, row) in enumerate(open_df.iterrows()):
                with cols[idx % 3]:
                    with st.container(border=True):
                        st.markdown(f"**{row['ticker'].replace('.NS','')}** · `{row['strategy']}`")
                        st.caption(f"{row['company_name']} · {row['sector']} · {row['timeframe']}")
                        c1, c2, c3 = st.columns(3)
                        c1.metric("Entry", f"₹{row['entry_price']:,.2f}")
                        c2.metric("Stop", f"₹{row['stop_loss']:,.2f}")
                        c3.metric("Target", f"₹{row['target_price']:,.2f}")
                        st.caption(f"Signal Date: {row['signal_date']} | R:R 1:{row['risk_reward']} | Held: {row['days_held']}d")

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

        fig = px.bar(summary, x="strategy", y="Win_Rate_%", text="Win_Rate_%",
                     title="Win Rate % by Strategy", color="strategy")
        st.plotly_chart(fig, use_container_width=True)

        st.subheader("Full Signal Ledger")
        st.dataframe(closed_df[[
            "signal_date", "ticker", "strategy", "timeframe",
            "entry_price", "stop_loss", "target_price",
            "status", "exit_date", "exit_price", "return_pct", "days_held"
        ]], use_container_width=True, hide_index=True)