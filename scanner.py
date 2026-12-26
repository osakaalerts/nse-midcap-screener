import os
from datetime import date
import pandas as pd
import numpy as np
import yfinance as yf
from supabase import create_client, Client

# Connect to Supabase using secret environment variables
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

MAX_HOLD_DAYS = {"1-5D": 5, "1-4W": 20}


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close = df["Close"].squeeze()
    high = df["High"].squeeze()
    low = df["Low"].squeeze()
    vol = df["Volume"].squeeze()

    df["EMA20"] = close.ewm(span=20, adjust=False).mean()
    df["EMA50"] = close.ewm(span=50, adjust=False).mean()
    df["VOL_AVG20"] = vol.rolling(20).mean()

    # RSI (14)
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    df["RSI14"] = 100 - (100 / (1 + rs))

    # ATR (14) for safer midcap stop-losses
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    df["ATR14"] = tr.rolling(14).mean()
    return df


def update_open_signals():
    res = supabase.table("signals_log").select("*").eq("status", "OPEN").execute()
    open_calls = res.data or []
    today_str = str(date.today())

    for call in open_calls:
        ticker = call["ticker"]
        try:
            hist = yf.download(ticker, period="10d", interval="1d", progress=False)
            if hist.empty:
                continue
            latest = hist.iloc[-1]
            hi = float(latest["High"].iloc[0] if isinstance(latest["High"], pd.Series) else latest["High"])
            lo = float(latest["Low"].iloc[0] if isinstance(latest["Low"], pd.Series) else latest["Low"])
            cl = float(latest["Close"].iloc[0] if isinstance(latest["Close"], pd.Series) else latest["Close"])

            entry = float(call["entry_price"])
            sl = float(call["stop_loss"])
            tgt = float(call["target_price"])
            days_held = int(call.get("days_held", 0)) + 1
            max_days = MAX_HOLD_DAYS.get(call["timeframe"], 20)

            status = "OPEN"
            exit_price = None
            exit_date = None
            return_pct = None

            if lo <= sl:
                status, exit_price, exit_date = "STOP_HIT", sl, today_str
            elif hi >= tgt:
                status, exit_price, exit_date = "TARGET_HIT", tgt, today_str
            elif days_held >= max_days:
                status, exit_price, exit_date = "TIME_EXIT", round(cl, 2), today_str

            if status != "OPEN":
                return_pct = round(((exit_price - entry) / entry) * 100, 2)

            supabase.table("signals_log").update({
                "status": status,
                "exit_date": exit_date,
                "exit_price": exit_price,
                "return_pct": return_pct,
                "days_held": days_held,
            }).eq("id", call["id"]).execute()
        except Exception as e:
            print(f"Error updating {ticker}: {e}")


def scan_for_new_signals():
    # the below 3 lines use the stocks mentioned in the csv file.
#    universe = pd.read_csv("universe.csv", encoding="utf-8-sig")
#    universe.columns = universe.columns.str.strip().str.lower()
#    print("Loaded columns:", list(universe.columns))

    # the below line will pick the latest one from NSE site

    NSE_URL = "https://www.niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv"
    try:
        import urllib.request, io
        req = urllib.request.Request(NSE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_csv = resp.read().decode("utf-8-sig")
        universe = pd.read_csv(io.StringIO(raw_csv))
        universe.columns = universe.columns.str.strip().str.lower()
        # Convert NSE official columns to our schema
        universe["ticker"] = universe["symbol"].str.strip() + ".NS"
        universe["company_name"] = universe["company name"].str.strip()
        universe["sector"] = universe["industry"].str.strip()
        print(f"Loaded {len(universe)} live Midcap 150 tickers from NSE.")
    except Exception as e:
        print(f"NSE download failed ({e}), falling back to local universe.csv")
        universe = pd.read_csv("universe.csv", encoding="utf-8-sig")
        universe.columns = universe.columns.str.strip().str.lower()

    # till this line, it will auto pick from NSE
    
    open_res = supabase.table("signals_log").select("ticker").eq("status", "OPEN").execute()
    open_tickers = {row["ticker"] for row in (open_res.data or [])}
    today_str = str(date.today())

    for _, row in universe.iterrows():
        ticker = row["ticker"]
        if ticker in open_tickers:
            continue

        try:
            df = yf.download(ticker, period="6mo", interval="1d", progress=False)
            if df.empty or len(df) < 60:
                continue

            # Flatten multi-index columns if returned by yfinance
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            df = compute_indicators(df).dropna()
            curr, prev = df.iloc[-1], df.iloc[-2]
            close = float(curr["Close"])
            open_p = float(curr["Open"])
            low = float(curr["Low"])
            vol = float(curr["Volume"])
            ema20, ema50 = float(curr["EMA20"]), float(curr["EMA50"])
            prev_ema20, prev_ema50 = float(prev["EMA20"]), float(prev["EMA50"])
            vol_avg = float(curr["VOL_AVG20"])
            rsi = float(curr["RSI14"])
            atr = float(curr["ATR14"])

            strategy = None
            timeframe = "1-4W"

            # 1. EMA Pullback (Highest probability)
            if (close > ema20 > ema50 and ema20 > prev_ema20 and ema50 > prev_ema50
                    and low <= ema20 * 1.015 and close > open_p and rsi > 50):
                strategy = "EMA Pullback"
                timeframe = "1-5D"

            # 2. Bullish Flag (Strong recent move + tight 5-day consolidation breakout)
            elif (df["Close"].iloc[-6] / df["Close"].iloc[-16] > 1.08
                    and close > float(df["High"].iloc[-6:-1].max())
                    and vol > vol_avg * 1.3):
                strategy = "Bullish Flag"
                timeframe = "1-4W"

            # 3. Breakout (3-week / 15-session consolidation + volume)
            elif (close > float(df["High"].iloc[-16:-1].max())
                    and vol >= vol_avg * 1.5 and close > ema20):
                strategy = "Breakout"
                timeframe = "1-4W"

            if strategy:
                sl = round(close - (1.5 * atr), 2)
                risk = close - sl
                if risk <= 0:
                    continue
                target = round(close + (2.0 * risk), 2)

                supabase.table("signals_log").insert({
                    "signal_date": today_str,
                    "ticker": ticker,
                    "company_name": row["company_name"],
                    "sector": row["sector"],
                    "timeframe": timeframe,
                    "strategy": strategy,
                    "entry_price": round(close, 2),
                    "stop_loss": sl,
                    "target_price": target,
                    "risk_reward": 2.00,
                    "status": "OPEN",
                    "days_held": 0,
                }).execute()
                print(f"New Signal: {ticker} | {strategy} | Entry: {close:.2f}")
        except Exception as e:
            print(f"Error scanning {ticker}: {e}")


if __name__ == "__main__":
    print("Updating open signals...")
    update_open_signals()
    print("Scanning Nifty Midcap 150 universe...")
    scan_for_new_signals()
    print("Done.")
