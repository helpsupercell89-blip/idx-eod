"""
RadarSaham IDX Terminal Pro — Auto Generator eod_latest.json (495+ Emiten BEI)
1. Otomatis menarik SEMUA emiten dari tickers_idx.json (OHLCV + IHSG ^JKSE)
   dan menghitung indikator teknikal lengkap + Money Flow Proxy (A/D & CMF).
2. Otomatis menggabungkan BROKER SUMMARY & FOREIGN FLOW ASLI jika salah satu tersedia:
   - File `broker_summary.json` / `broker_summary.csv` di repo, ATAU
   - Endpoint API berlisensi/pribadi via GitHub Secrets: BROKER_API_URL & BROKER_API_KEY.
   (Catatan: Yahoo Finance gratis TIDAK menyediakan kode broker YP/ZP/AK.)
"""
import csv
import json
import os
import urllib.request
from datetime import datetime
import pandas as pd
import yfinance as yf

TICKERS_FILE = "tickers_idx.json"
BROKER_JSON = "broker_summary.json"
BROKER_CSV = "broker_summary.csv"

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, 1e-9)
    return 100 - (100 / (1 + rs))

def calc_macd_hist(series):
    ema12 = series.ewm(span=12, adjust=False).mean()
    ema26 = series.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    return macd - signal

def calc_cmf(df, period=20):
    high, low, close, vol = df["High"], df["Low"], df["Close"], df["Volume"]
    mfm = ((close - low) - (high - close)) / (high - low).replace(0, 1e-9)
    mfv = mfm * vol
    return mfv.tail(period).sum() / max(1.0, vol.tail(period).sum())

def load_broker_overlay():
    """
    Format broker_summary.json:
    {
      "BBCA": {
        "avgBandar": 9710,
        "foreignNet": 185.4,
        "conc": 58,
        "brokers": [{"code": "ZP", "net": 112.5}, {"code": "YP", "net": -68.4}]
      }
    }
    Format broker_summary.csv:
    code,avgBandar,foreignNet,conc,buyBrokers,sellBrokers
    BBCA,9710,185.4,58,ZP:112.5|AK:74.2,YP:-68.4|CC:-41.2
    """
    overlay = {}
    api_url = os.getenv("BROKER_API_URL", "").strip()
    api_key = os.getenv("BROKER_API_KEY", "").strip()
    if api_url:
        try:
            req = urllib.request.Request(api_url, headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict):
                    overlay.update({k.upper(): v for k, v in data.items()})
                    print(f"Loaded broker overlay from API: {len(overlay)} tickers")
                    return overlay
        except Exception as e:
            print(f"Broker API skipped: {e}")

    if os.path.exists(BROKER_JSON):
        with open(BROKER_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                overlay.update({k.upper(): v for k, v in data.items()})
                print(f"Loaded broker overlay from {BROKER_JSON}: {len(overlay)} tickers")
                return overlay

    if os.path.exists(BROKER_CSV):
        with open(BROKER_CSV, "r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                code = (row.get("code") or "").strip().upper()
                if not code:
                    continue
                brokers = []
                for field in ("buyBrokers", "sellBrokers"):
                    raw = (row.get(field) or "").strip()
                    if not raw:
                        continue
                    for part in raw.split("|"):
                        if ":" in part:
                            bc, val = part.split(":", 1)
                            brokers.append({"code": bc.strip().upper(), "net": float(val)})
                overlay[code] = {
                    "avgBandar": float(row.get("avgBandar") or 0),
                    "foreignNet": float(row.get("foreignNet") or 0),
                    "conc": float(row.get("conc") or 0),
                    "brokers": brokers,
                }
        print(f"Loaded broker overlay from {BROKER_CSV}: {len(overlay)} tickers")
    return overlay

def fetch_ihsg():
    df = yf.Ticker("^JKSE").history(period="6mo")
    if df.empty or len(df) < 2:
        return None
    close = df["Close"]
    last = float(close.iloc[-1])
    prev = float(close.iloc[-2])
    return {
        "close": round(last, 2),
        "chgPct": round(((last - prev) / prev) * 100, 2),
        "chgPts": round(last - prev, 2),
        "support": round(float(df["Low"].tail(20).min())),
        "resistance": round(float(df["High"].tail(20).max())),
        "ema20": round(float(close.ewm(span=20, adjust=False).mean().iloc[-1])),
        "ema50": round(float(close.ewm(span=50, adjust=False).mean().iloc[-1])),
        "rsi": round(float(calc_rsi(close).iloc[-1]), 1),
        "foreignNet": 0.0,
    }

def main():
    with open(TICKERS_FILE, "r", encoding="utf-8") as f:
        universe = json.load(f)  # [[sector, code, name, ref_price], ...]

    broker_map = load_broker_overlay()
    symbols = [f"{item[1]}.JK" for item in universe]

    # Batch download agar 495 emiten cepat & tidak kena rate limit
    print(f"Batch downloading {len(symbols)} IDX tickers...")
    batch = yf.download(symbols, period="1y", group_by="ticker", threads=True, progress=False)

    stocks = []
    for sector, code, name, _ in universe:
        sym = f"{code}.JK"
        try:
            df = batch[sym] if len(symbols) > 1 and sym in batch.columns.levels[0] else None
            if df is None:
                continue
            df = df.dropna(subset=["Close"])
            if df.empty or len(df) < 55:
                continue
            close = df["Close"]
            last = float(close.iloc[-1])
            prev = float(close.iloc[-2])
            open_p = float(df["Open"].iloc[-1])
            high_p = float(df["High"].iloc[-1])
            low_p = float(df["Low"].iloc[-1])
            ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
            ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
            ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1]) if len(df) >= 200 else ema50
            rsi = float(calc_rsi(close).iloc[-1])
            macd_h = float(calc_macd_hist(close).iloc[-1])
            vol_avg = float(df["Volume"].tail(20).mean()) or 1.0
            vol_r = float(df["Volume"].iloc[-1]) / vol_avg
            low14 = float(df["Low"].tail(14).min())
            high14 = float(df["High"].tail(14).max())
            stoch_k = ((last - low14) / max(1.0, (high14 - low14))) * 100
            tr = pd.concat([
                df["High"] - df["Low"],
                (df["High"] - close.shift()).abs(),
                (df["Low"] - close.shift()).abs(),
            ], axis=1).max(axis=1)
            atr = float(tr.tail(14).mean())
            cmf = float(calc_cmf(df, 20))
            chg = ((last - prev) / prev) * 100
            candle = (
                "Breakout Bar" if chg >= 2.0 and last > open_p
                else ("Bullish Engulfing" if last > open_p and chg > 0
                else ("Bearish Engulfing" if last < open_p and chg < -1 else "Inside Bar"))
            )

            # Gabungkan broker summary asli jika tersedia; jika tidak, pakai VWAP proxy jujur (brokers=[])
            ov = broker_map.get(code.upper(), {})
            brokers = ov.get("brokers") or []
            avg_bandar = round(float(ov.get("avgBandar") or ema20))
            foreign_net = round(float(ov.get("foreignNet") or 0.0), 1)
            conc = round(float(ov.get("conc") or max(0, min(100, (cmf + 1) * 50))))

            stocks.append({
                "code": code,
                "name": name,
                "sector": sector,
                "close": round(last),
                "high": round(high_p),
                "low": round(low_p),
                "chg": round(chg, 2),
                "ema20": round(ema20),
                "ema50": round(ema50),
                "ema200": round(ema200),
                "rsi": round(rsi, 1),
                "macdHist": round(macd_h, 1),
                "stochK": round(stoch_k, 1),
                "atr": max(1, round(atr)),
                "volRatio": round(vol_r, 2),
                "support": round(float(df["Low"].tail(20).min())),
                "resistance": round(float(df["High"].tail(20).max())),
                "avgBandar": avg_bandar,
                "foreignNet": foreign_net,
                "candle": candle,
                "conc": conc,
                "brokers": brokers,
            })
        except Exception as e:
            print(f"Skip {code}: {e}")

    payload = {
        "eodDate": datetime.utcnow().strftime("%Y-%m-%d"),
        "ihsg": fetch_ihsg(),
        "brokerSource": "Overlay Aktif" if broker_map else "OHLCV Only (tanpa kode broker)",
        "stocks": stocks,
    }
    with open("eod_latest.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Saved eod_latest.json with {len(stocks)}/{len(universe)} stocks.")

if __name__ == "__main__":
    main()
