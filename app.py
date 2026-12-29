import streamlit as st
import pandas as pd
import yfinance as yf
import plotly.express as px
from supabase import create_client

st.set_page_config(page_title="NSE Midcap Swing Screener", layout="wide")

WATCHLIST_STRAT = "10 EMA Box (Watchlist)"

st.markdown("""
<style>
    .stApp {
        background-color: #F4F6F9;
    }
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2rem;
    }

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
        font-size: 10.5px;
        font-weight: 700;
        padding: 4px 10px;
        border-radius: 999px;
        text-transform: uppercase;
        letter-spacing: 0.03em;
        white-space: nowrap;
    }

    .stock-meta {
        font-size: 12.5px;
        color: #475569;
        margin-bottom: 12px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    .price-grid {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
        padding: 10px 12px;
        background-color: #F8FAFC;
        border-radius: 8px;
        border: 1px solid #E2E8F0;
        margin-bottom: 10px;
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

    .entry-label, .entry-value { color: #1E40AF; }
    .stop-label, .stop-value   { color: #DC2626; }
    .target-label, .target-value { color: #059669; }
    .box-low-label, .box-low-value { color: #475569; }
    .box-high-label, .box-high-value { color: #1E40AF; }
    .trigger-label, .trigger-value { color: #D97706; }

    .card-subinfo {
        font-size: 11px;
        color: #475569;
        margin-bottom: 8px;
    }
    .card-footer {
        display: flex;
        justify-content: space-between;
        font-size: 11px;
        color: #64748B;
        font-weight: 500;
    }
</style>
""", unsafe_allow_html=True)

STRATEGY_COLORS = {
    "EMA PullBack 20>50":     {"accent": "#4F46E5", "bg": "#EEF2FF", "text": "#3730A3"},
    "10 EMA Box":             {"accent": "#0EA5E9", "bg": "#E0F2FE", "text": "#0369A1"},
    "10 EMA Box (Watchlist)": {"accent": "#D97706", "bg": "#FEF3C7", "text": "#92400E"},
    "Breakout":               {"accent": "#059669", "bg": "#ECFDF5", "text": "#065F46"},
}
DEFAULT_COLOR = {"accent": "#475569", "bg": "#F1F5F9", "text": "#334155"}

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

def fmt_trade_entry(val):
    if pd.isna(val) or val is None:
        return "TBD"
    return f"₹{float(val):,.2f}"

def fmt_trade_date(val):
    if pd.isna(val) or val is None or str(val).strip() == "":
        return "TBD"
    return str(val)

# --- TOP GLOBAL BAR ---
st.title("NSE Midcap Swing Screener")
regime_text, nifty_val, is_bullish = get_market_regime()
df = load_signals()

kpi1, kpi2, kpi3, kpi4 = st.columns(4)
kpi1.metric("Nifty 50 Regime", f"{nifty_val:,.1f}" if nifty_val else "—", regime_text,
            delta_color="normal" if is_bullish else "inverse")

if not df.empty:
    real_trades = df[df["strategy"] != WATCHLIST_STRAT]
    closed_real = real_trades[real_trades["status"] != "OPEN"]
    wins = closed_real[closed_real["status"] == "TARGET_HIT"]
    win_rate = (len(wins) / len(closed_real) * 100) if len(closed_real) > 0 else 0.0
    avg_ret = closed_real["return_pct"].mean() if len(closed_real) > 0 else 0.0
    open_count = len(real_trades[real_trades["status"] == "OPEN"])
else:
    win_rate, avg_ret, open_count = 0.0, 0.0, 0

kpi2.metric("Active Open Calls", open_count)
kpi3.metric("Historical Win Rate", f"{win_rate:.1f}%")
kpi4.metric("Avg Closed Return", f"{avg_ret:+.2f}%")

st.divider()

tab1, tab2, tab3 = st.tabs(["Live Signal Screener", "Next Inline", "Historical Performance Log"])

with tab1:
    if df.empty:
        st.info("No active OPEN signals yet. Run the daily scanner workflow in GitHub Actions to populate calls.")
    else:
        open_df = df[(df["status"] == "OPEN") & (df["strategy"] != WATCHLIST_STRAT)].copy()
        if open_df.empty:
            st.info("No active trade signals right now. Check the **Next Inline** tab for upcoming watchlist setups.")
        else:
            f1, f2, f3 = st.columns([1.2, 1.5, 1])
            tf_filter = f1.selectbox("Timeframe", ["All", "1-10D", "1-4W"], key="live_tf")
            strat_filter = f2.multiselect("Strategy", sorted(open_df["strategy"].unique().tolist()), key="live_strat")
            view_mode = f3.radio("View Mode", ["Card Grid", "Table View"], horizontal=True, key="live_view")

            if tf_filter != "All":
                open_df = open_df[open_df["timeframe"] == tf_filter]
            if strat_filter:
                open_df = open_df[open_df["strategy"].isin(strat_filter)]

            if "trade_entry_price" not in open_df.columns:
                open_df["trade_entry_price"] = None
            if "trade_date" not in open_df.columns:
                open_df["trade_date"] = None

            if view_mode == "Table View":
                tbl = open_df.copy()
                tbl["trade_date_disp"] = tbl["trade_date"].apply(fmt_trade_date)
                tbl["trade_entry_disp"] = tbl["trade_entry_price"].apply(fmt_trade_entry)
                display_cols = [
                    "signal_date", "entry_price", "trade_date_disp", "trade_entry_disp",
                    "ticker", "company_name", "strategy", "timeframe",
                    "stop_loss", "target_price", "days_held"
                ]
                st.dataframe(
                    tbl[display_cols],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "signal_date": "Signal Date",
                        "entry_price": st.column_config.NumberColumn("Signal Date Close", format="₹%.2f"),
                        "trade_date_disp": "Trade Date",
                        "trade_entry_disp": "Trade Entry Price",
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
                    trade_entry_str = fmt_trade_entry(row.get("trade_entry_price"))
                    trade_date_str = fmt_trade_date(row.get("trade_date"))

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
                                <span class="price-label entry-label">Trade Entry</span>
                                <span class="price-value entry-value">{trade_entry_str}</span>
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
                        <div class="card-subinfo">
                            Signal Close: <b>₹{row['entry_price']:,.2f}</b> ({row['signal_date']}) · Trade Date: <b>{trade_date_str}</b>
                        </div>
                        <div class="card-footer">
                            <span>R:R 1:{row['risk_reward']}</span>
                            <span>Held: {row['days_held']}d</span>
                        </div>
                    </div>
                    """
                    with cols[idx % 3]:
                        st.markdown(card_html, unsafe_allow_html=True)

with tab2:
    st.caption("Potential **10 EMA Box** candidates still consolidating inside the box. These are **not** active trades until price closes above the **Trigger Price**.")
    if df.empty:
        st.info("No watchlist candidates yet.")
    else:
        wl_df = df[(df["status"] == "OPEN") & (df["strategy"] == WATCHLIST_STRAT)].copy()
        if wl_df.empty:
            st.info("No active **Next Inline** watchlist candidates right now.")
        else:
            wl_df["box_high"] = wl_df["entry_price"].astype(float)
            wl_df["box_low"] = (wl_df["stop_loss"].astype(float) / 0.995).round(2)
            wl_df["trigger_price"] = (wl_df["box_high"] * 1.001).round(2)

            view_wl = st.radio("View Mode", ["Card Grid", "Table View"], horizontal=True, key="wl_view")
            if view_wl == "Table View":
                st.dataframe(
                    wl_df[["signal_date", "ticker", "company_name", "sector", "box_low", "box_high", "trigger_price", "stop_loss", "days_held"]],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "box_low": st.column_config.NumberColumn("Box Low", format="₹%.2f"),
                        "box_high": st.column_config.NumberColumn("Box High", format="₹%.2f"),
                        "trigger_price": st.column_config.NumberColumn("Trigger Price", format="₹%.2f"),
                        "stop_loss": st.column_config.NumberColumn("Invalidation SL", format="₹%.2f"),
                    }
                )
            else:
                cols = st.columns(3)
                theme = STRATEGY_COLORS[WATCHLIST_STRAT]
                for idx, (_, row) in enumerate(wl_df.iterrows()):
                    ticker_clean = row["ticker"].replace(".NS", "")
                    company = row.get("company_name") or ""
                    sector = row.get("sector") or ""
                    card_html = f"""
                    <div class="signal-card" style="border-top-color: {theme['accent']};">
                        <div class="card-header">
                            <span class="stock-ticker">{ticker_clean}</span>
                            <span class="strategy-badge" style="background:{theme['bg']}; color:{theme['text']};">Next Inline</span>
                        </div>
                        <div class="stock-meta" title="{company} · {sector}">
                            {company} · {sector} · <b>10 EMA Box</b>
                        </div>
                        <div class="price-grid">
                            <div class="price-box">
                                <span class="price-label box-low-label">Box Low</span>
                                <span class="price-value box-low-value">₹{row['box_low']:,.2f}</span>
                            </div>
                            <div class="price-box">
                                <span class="price-label box-high-label">Box High</span>
                                <span class="price-value box-high-value">₹{row['box_high']:,.2f}</span>
                            </div>
                            <div class="price-box">
                                <span class="price-label trigger-label">Trigger</span>
                                <span class="price-value trigger-value">₹{row['trigger_price']:,.2f}</span>
                            </div>
                        </div>
                        <div class="card-footer">
                            <span>📅 {row['signal_date']}</span>
                            <span>Invalidation SL: ₹{row['stop_loss']:,.2f} · Day {row['days_held']}</span>
                        </div>
                    </div>
                    """
                    with cols[idx % 3]:
                        st.markdown(card_html, unsafe_allow_html=True)

with tab3:
    if df.empty or df[df["status"] != "OPEN"].empty:
        st.info("Closed calls and invalidated/validated watchlist items will appear here.")
    else:
        closed_all = df[df["status"] != "OPEN"].copy()
        if "trade_entry_price" not in closed_all.columns:
            closed_all["trade_entry_price"] = None
        if "trade_date" not in closed_all.columns:
            closed_all["trade_date"] = None

        closed_trades = closed_all[closed_all["strategy"] != WATCHLIST_STRAT].copy()
        if not closed_trades.empty:
            summary = closed_trades.groupby("strategy").agg(
                Total_Calls=("id", "count"),
                Wins=("status", lambda s: (s == "TARGET_HIT").sum()),
                Avg_Return_Pct=("return_pct", "mean")
            ).reset_index()
            summary["Win_Rate_%"] = (summary["Wins"] / summary["Total_Calls"] * 100).round(1)
            st.subheader("Performance by Strategy (Real Trades Only)")
            st.dataframe(summary, use_container_width=True, hide_index=True)

            fig = px.bar(
                summary,
                x="strategy",
                y="Win_Rate_%",
                text="Win_Rate_%",
                title="Win Rate % by Strategy",
                color="strategy",
                color_discrete_map={
                    "EMA PullBack 20>50": "#4F46E5",
                    "10 EMA Box": "#0EA5E9",
                    "Breakout": "#059669",
                }
            )
            st.plotly_chart(fig, use_container_width=True)

        st.subheader("Full Signal & Watchlist Ledger")
        ledger = closed_all.copy()
        ledger["trade_date_disp"] = ledger["trade_date"].apply(fmt_trade_date)
        ledger["trade_entry_disp"] = ledger["trade_entry_price"].apply(fmt_trade_entry)
        st.dataframe(
            ledger[[
                "signal_date", "entry_price", "trade_date_disp", "trade_entry_disp",
                "ticker", "strategy", "timeframe", "stop_loss", "target_price",
                "status", "exit_date", "exit_price", "return_pct", "days_held"
            ]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "signal_date": "Signal Date",
                "entry_price": st.column_config.NumberColumn("Signal Date Close", format="₹%.2f"),
                "trade_date_disp": "Trade Date",
                "trade_entry_disp": "Trade Entry Price",
                "stop_loss": st.column_config.NumberColumn("Stop-Loss", format="₹%.2f"),
                "target_price": st.column_config.NumberColumn("Target", format="₹%.2f"),
                "exit_price": st.column_config.NumberColumn("Exit Price", format="₹%.2f"),
                "return_pct": st.column_config.NumberColumn("Return %", format="%.2f%%"),
            }
        )
