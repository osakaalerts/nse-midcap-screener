import io
import os
import urllib.request
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import yfinance as yf
from supabase import create_client

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

MAX_HOLD_DAYS = {
    "1-10D": 10,
    "1-4W": 20,
}

WATCHLIST_STRAT = "10 EMA Box (Watchlist)"
NSE_URL = "https://www.niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv"


def load_universe() -> pd.DataFrame:
    try:
        req = urllib.request.Request(NSE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw_csv = resp.read().decode("utf-8-sig")
        df = pd.read_csv(io.StringIO(raw_csv))
        df.columns = df.columns.str.strip().str.lower()
        df["ticker"] = df["symbol"].str.strip() + ".NS"
        df["company_name"] = df["company name"].str.strip()
        df["sector"] = df["industry"].str.strip()
        print(f"Loaded {len(df)} live Midcap 150 tickers from NSE.")
        return df[["ticker", "company_name", "sector"]]
    except Exception as e:
        print(f"NSE download failed ({e}), falling back to local universe.csv")
        df = pd.read_csv("universe.csv", encoding="utf-8-sig")
        df.columns = df.columns.str.strip().str.lower()
        return df


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close, high, low, vol = df["Close"], df["High"], df["Low"], df["Volume"]

    df["EMA10"] = close.ewm(span=10, adjust=False).mean()
    df["EMA20"] = close.ewm(span=20, adjust=False).mean()
    df["EMA21"] = close.ewm(span=21, adjust=False).mean()
    df["EMA50"] = close.ewm(span=50, adjust=False).mean()

    df["VOL_AVG20"] = vol.rolling(20).mean()
    df["VOL_AVG50"] = vol.rolling(50).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    df["RSI14"] = 100 - (100 / (1 + rs))

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    df["ATR14"] = tr.rolling(14).mean()

    return df.dropna()


def check_10_ema_box_breakout(df: pd.DataFrame):
    """Stage 2: '10 EMA Box' (Confirmed Breakout)."""
    n = len(df)
    if n < 60:
        return None

    for bo_offset in (0, 1, 2):
        bo_idx = n - 1 - bo_offset

        after_bo = df.iloc[bo_idx:]
        if not (after_bo["Close"] >= after_bo["EMA10"]).all():
            continue

        bo_close = float(df["Close"].iloc[bo_idx])

        for box_len in range(15, 3, -1):
            box_end = bo_idx - 1
            box_start = box_end - box_len + 1
            if box_start < 31:
                continue

            box = df.iloc[box_start:box_end + 1]

            if not (box["Close"] >= box["EMA10"]).all():
                continue

            first = df.iloc[box_start]
            if not (float(first["EMA10"]) > float(first["EMA21"]) > float(first["EMA50"])):
                continue

            pre_box_close = float(df["Close"].iloc[box_start - 1])
            low_30 = float(df["Close"].iloc[box_start - 31:box_start - 1].min())
            if low_30 <= 0 or (pre_box_close / low_30) < 1.10:
                continue

            box_high = float(box["High"].max())
            box_low = float(box["Low"].min())
            if box_low <= 0 or ((box_high - box_low) / box_low) > 0.10:
                continue

            if bo_close <= box_high:
                continue
            if not (after_bo["Close"] > box_high).all():
                continue

            vol_avg50 = float(df["VOL_AVG50"].iloc[bo_idx])
            vol_ratio = (float(df["Volume"].iloc[bo_idx]) / vol_avg50) if vol_avg50 > 0 else 0.0
            return round(box_low, 2), round(box_high, 2), round(vol_ratio, 2), box_len

    return None


def check_10_ema_box_watchlist(df: pd.DataFrame):
    """Stage 1: '10 EMA Box (Watchlist)' (In a box, not broken out yet)."""
    n = len(df)
    if n < 60:
        return None

    box_end = n - 1
    for box_len in range(15, 3, -1):
        box_start = box_end - box_len + 1
        if box_start < 31:
            continue

        box = df.iloc[box_start:box_end + 1]

        if not (box["Close"] >= box["EMA10"]).all():
            continue

        first = df.iloc[box_start]
        if not (float(first["EMA10"]) > float(first["EMA21"]) > float(first["EMA50"])):
            continue

        pre_box_close = float(df["Close"].iloc[box_start - 1])
        low_30 = float(df["Close"].iloc[box_start - 31:box_start - 1].min())
        if low_30 <= 0 or (pre_box_close / low_30) < 1.10:
            continue

        box_high = float(box["High"].max())
        box_low = float(box["Low"].min())
        if box_low <= 0 or ((box_high - box_low) / box_low) > 0.10:
            continue

        prior_box_high = float(df["High"].iloc[box_start:box_end].max())
        today_close = float(df["Close"].iloc[box_end])
        if today_close > prior_box_high:
            continue

        return round(box_low, 2), round(box_high, 2), box_len

    return None


def update_open_signals():
    print("Updating open signals...")
    res = supabase.table("signals_log").select("*").eq("status", "OPEN").execute()
    open_rows = res.data or []
    if not open_rows:
        print("No open signals to update.")
        return

    open_box_tickers = {
        r["ticker"] for r in open_rows if r.get("strategy") == "10 EMA Box"
    }
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for row in open_rows:
        ticker = row["ticker"]
        strat = row.get("strategy", "")
        sig_date = pd.to_datetime(row["signal_date"])
        try:
            df = yf.download(ticker, period="3mo", interval="1d", progress=False)
            if df.empty or len(df) < 15:
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
            after = df[df.index > sig_date]
            if after.empty:
                continue

            update_payload = {}

            # --- LOCK IN NEXT TRADING DAY OPEN PRICE ONCE (never overwrite once set) ---
            trade_entry_price = row.get("trade_entry_price")
            trade_date = row.get("trade_date")

            if strat != WATCHLIST_STRAT and trade_entry_price is None:
                first_trade_bar = after.iloc[0]
                trade_date = after.index[0].strftime("%Y-%m-%d")
                trade_entry_price = round(float(first_trade_bar["Open"]), 2)
                update_payload["trade_date"] = trade_date
                update_payload["trade_entry_price"] = trade_entry_price
                print(f"Locked Trade Entry for {ticker} ({strat}): {trade_date} Open @ ₹{trade_entry_price:.2f}")

            latest_bar = after.iloc[-1]
            latest_close = float(latest_bar["Close"])
            latest_ema10 = float(latest_bar["EMA10"])
            latest_hi = float(after["High"].max())
            latest_lo = float(after["Low"].min())
            latest_date = after.index[-1].strftime("%Y-%m-%d")
            days_held = len(after)
            max_days = MAX_HOLD_DAYS.get(row["timeframe"], 20)

            signal_close = float(row["entry_price"])  # Signal date close price (or box_high for watchlist)
            sl = float(row["stop_loss"])
            target = float(row["target_price"])

            # Use Trade Entry Price for return % calculations once available
            calc_entry = float(trade_entry_price) if trade_entry_price is not None else signal_close

            new_status = "OPEN"
            exit_price = None
            exit_date = None
            ret_pct = None

            if strat == WATCHLIST_STRAT:
                if latest_lo <= sl:
                    new_status = "WATCHLIST_INVALIDATED"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date
                    ret_pct = 0.0
                elif latest_close > signal_close:
                    new_status = "WATCHLIST_VALID"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date
                    ret_pct = 0.0

                    if ticker not in open_box_tickers:
                        risk = max(latest_close - sl, 0.01)
                        new_target = round(latest_close + 2.0 * risk, 2)
                        bo_payload = {
                            "signal_date": latest_date or today_str,
                            "trade_date": None,
                            "trade_entry_price": None,  # TBD until next trading session open
                            "ticker": ticker,
                            "company_name": row.get("company_name", ""),
                            "sector": row.get("sector", ""),
                            "strategy": "10 EMA Box",
                            "timeframe": "1-4W",
                            "entry_price": round(latest_close, 2),
                            "stop_loss": sl,
                            "target_price": new_target,
                            "risk_reward": 2.0,
                            "status": "OPEN",
                            "days_held": 0,
                        }
                        supabase.table("signals_log").insert(bo_payload).execute()
                        open_box_tickers.add(ticker)
                        print(f"Promoted {ticker}: WATCHLIST_VALID -> created 10 EMA Box signal (Trade Entry: TBD)")
                elif days_held >= 15:
                    new_status = "WATCHLIST_INVALIDATED"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date
                    ret_pct = 0.0

            elif strat == "10 EMA Box":
                if latest_lo <= sl:
                    new_status = "STOP_HIT"
                    exit_price = sl
                    exit_date = latest_date
                elif latest_close < latest_ema10:
                    new_status = "STOP_HIT"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date
                elif days_held >= max_days:
                    new_status = "TIME_EXIT"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date
            else:
                if latest_lo <= sl:
                    new_status = "STOP_HIT"
                    exit_price = sl
                    exit_date = latest_date
                elif latest_hi >= target:
                    new_status = "TARGET_HIT"
                    exit_price = target
                    exit_date = latest_date
                elif days_held >= max_days:
                    new_status = "TIME_EXIT"
                    exit_price = round(latest_close, 2)
                    exit_date = latest_date

            update_payload["days_held"] = days_held
            if new_status != "OPEN":
                if ret_pct is None:
                    ret_pct = round(((exit_price - calc_entry) / calc_entry) * 100, 2)
                update_payload.update({
                    "status": new_status,
                    "exit_price": exit_price,
                    "exit_date": exit_date,
                    "return_pct": ret_pct,
                })
                print(f"Closed {ticker} ({strat}): {new_status} ({ret_pct:+.2f}%)")

            supabase.table("signals_log").update(update_payload).eq("id", row["id"]).execute()
        except Exception as e:
            print(f"Error updating {ticker}: {e}")


def scan_for_new_signals():
    print("Scanning Nifty Midcap 150 universe...")
    universe = load_universe()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    existing = supabase.table("signals_log").select("ticker,strategy").eq("status", "OPEN").execute()
    open_pairs = {(r["ticker"], r["strategy"]) for r in (existing.data or [])}

    for _, row in universe.iterrows():
        ticker = str(row["ticker"]).strip()
        company = str(row.get("company_name", "")).strip()
        sector = str(row.get("sector", "")).strip()

        try:
            df = yf.download(ticker, period="1y", interval="1d", progress=False)
            if df.empty or len(df) < 80:
                continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            df = compute_indicators(df)
            if len(df) < 60:
                continue

            curr, prev = df.iloc[-1], df.iloc[-2]
            close = float(curr["Close"])
            open_p = float(curr["Open"])
            low = float(curr["Low"])
            vol = float(curr["Volume"])
            ema20, ema50 = float(curr["EMA20"]), float(curr["EMA50"])
            prev_ema20, prev_ema50 = float(prev["EMA20"]), float(prev["EMA50"])
            vol_avg20 = float(curr["VOL_AVG20"])
            rsi = float(curr["RSI14"])
            atr = float(curr["ATR14"])

            signals_to_insert = []

            # Strategy 1: EMA PullBack 20>50 (1-10D)
            if (close > ema20 > ema50 and ema20 > prev_ema20 and ema50 > prev_ema50
                    and low <= ema20 * 1.015 and close > open_p and rsi > 50 and atr > 0):
                sl = round(close - 1.5 * atr, 2)
                target = round(close + 2.0 * (close - sl), 2)
                signals_to_insert.append(("EMA PullBack 20>50", "1-10D", close, sl, target, 2.0))

            # Strategy 2: 10 EMA Box (Confirmed Breakout, 1-4W)
            box_bo = check_10_ema_box_breakout(df)
            if box_bo is not None:
                box_low, box_high, vol_ratio, box_len = box_bo
                sl = round(box_low * 0.995, 2)
                risk = max(close - sl, 0.01)
                target = round(close + 2.0 * risk, 2)
                signals_to_insert.append(("10 EMA Box", "1-4W", close, sl, target, 2.0))
            else:
                # Strategy 2b: 10 EMA Box (Watchlist)
                box_wl = check_10_ema_box_watchlist(df)
                if box_wl is not None:
                    box_low, box_high, box_len = box_wl
                    sl = round(box_low * 0.995, 2)
                    risk = max(box_high - sl, 0.01)
                    target = round(box_high + 2.0 * risk, 2)
                    signals_to_insert.append((WATCHLIST_STRAT, "1-4W", box_high, sl, target, 2.0))

            # Strategy 3: Breakout (1-4W)
            if (close > float(df["High"].iloc[-16:-1].max())
                    and vol >= vol_avg20 * 1.5 and close > ema20 and atr > 0):
                sl = round(close - 1.5 * atr, 2)
                target = round(close + 2.0 * (close - sl), 2)
                signals_to_insert.append(("Breakout", "1-4W", close, sl, target, 2.0))

            for strategy, timeframe, sig_close, sl, target, rr in signals_to_insert:
                if (ticker, strategy) in open_pairs:
                    continue
                payload = {
                    "signal_date": today_str,
                    "trade_date": None,          # Filled on next trading day
                    "trade_entry_price": None,   # Displayed as 'TBD' until next session open
                    "ticker": ticker,
                    "company_name": company,
                    "sector": sector,
                    "strategy": strategy,
                    "timeframe": timeframe,
                    "entry_price": round(sig_close, 2),  # Signal date close price (or box_high for watchlist)
                    "stop_loss": sl,
                    "target_price": target,
                    "risk_reward": rr,
                    "status": "OPEN",
                    "days_held": 0,
                }
                supabase.table("signals_log").insert(payload).execute()
                open_pairs.add((ticker, strategy))
                print(f"New Signal: {ticker} | {strategy} | Signal Close ₹{sig_close:.2f} | Trade Entry: TBD")

        except Exception as e:
            print(f"Error scanning {ticker}: {e}")


if __name__ == "__main__":
    update_open_signals()
    scan_for_new_signals()
    
