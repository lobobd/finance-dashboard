import json
from datetime import datetime, timezone, timedelta
import requests
import yfinance as yf

TW_TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TW_TZ)

SYMBOLS = {
    "USD/TWD": "TWD=X",
    "JPY/TWD": "JPYTWD=X",
    "US6M": "^IRX",
    "US2Y": "2YY=F",
    "US5Y": "^FVX",
    "US10Y": "^TNX",
    "US20Y": "^TYX",
    "GOLD": "GC=F",
    "OIL": "CL=F",
    "VIX": "^VIX",
    "BTC": "BTC-USD",
    "NIKKEI": "^N225",
    "KOSPI": "^KS11",
    "TSM": "TSM",
    "NVDA": "NVDA",
    "SOX": "^SOX",
    "NQmain": "NQ=F",
    "ESmain": "ES=F",
}

def fetch_global_markets():
    result = {}
    for name, ticker in SYMBOLS.items():
        try:
            hist = yf.Ticker(ticker).history(period="5d")
            if len(hist) >= 2:
                close = float(hist["Close"].iloc[-1])
                prev = float(hist["Close"].iloc[-2])
                pct = ((close - prev) / prev) * 100
                result[name] = {
                    "price": round(close, 4 if "TWD" in name else 2),
                    "change_pct": round(pct, 2),
                }
        except Exception as e:
            print(f"[WARN] {name} ({ticker}) 抓取失敗: {e}")
    return result

def fetch_twse_institutional():
    """從今天往回找最多 7 天，抓取最近一個交易日的台股大盤三大法人買賣金額 (BFI82U)"""
    for days_back in range(7):
        target_date = (NOW - timedelta(days=days_back)).strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json&dayDate={target_date}"
        try:
            res = requests.get(url, timeout=15).json()
            if res.get("stat") == "OK" and res.get("data"):
                print(f"[INFO] 成功取得 {target_date} 大盤三大法人資料")
                return {
                    "status": "OK",
                    "date": res.get("date", target_date),
                    "data": res.get("data", []),
                }
        except Exception as e:
            print(f"[WARN] TWSE BFI82U ({target_date}) 抓取失敗: {e}")
    return {"status": "non_trading_day_or_not_updated", "data": []}

def fetch_twse_prices(target_date):
    """改用 TWSE MI_INDEX 抓取指定交易日全市場上市個股收盤價與漲跌"""
    url = f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={target_date}&type=ALLBUT0999&response=json"
    price_map = {}
    try:
        res = requests.get(url, timeout=20).json()
        if res.get("stat") != "OK":
            return price_map
        for tbl in res.get("tables", []):
            if "每日收盤行情" in tbl.get("title", ""):
                for row in tbl.get("data", []):
                    code = row[0].strip()
                    if not code.isdigit() or len(code) > 5:
                        continue
                    try:
                        close_str = row[8].replace(",", "").strip()
                        if not close_str or close_str == "--":
                            continue
                        close = float(close_str)
                        sign_raw = row[9]
                        diff_str = row[10].replace(",", "").strip()
                        diff = float(diff_str) if diff_str and diff_str != "--" else 0.0
                        if "-" in sign_raw:
                            diff = -diff
                        prev = close - diff
                        pct = (diff / prev * 100) if prev > 0 else 0.0
                        price_map[code] = {
                            "close": round(close, 2),
                            "change": round(diff, 2),
                            "change_pct": round(pct, 2),
                        }
                    except (ValueError, IndexError):
                        continue
                break
        print(f"[INFO] 成功取得 {target_date} 全市場收盤價，共 {len(price_map)} 檔")
    except Exception as e:
        print(f"[WARN] TWSE MI_INDEX ({target_date}) 抓取失敗: {e}")
    return price_map

def fetch_technicals(tech_list=("2330", "3037", "2317", "2308", "2454", "2059", "3008", "2383", "2368")):
    """透過 yfinance 計算指定個股的 KD(9,3,3) 與 MACD(12,26,9)"""
    tech_map = {}
    for code in tech_list:
        try:
            df = yf.Ticker(f"{code}.TW").history(period="6mo")
            if len(df) < 35:
                continue
            close = df["Close"]
            high = df["High"]
            low = df["Low"]

            # KD (9, 3, 3)
            low_9 = low.rolling(window=9).min()
            high_9 = high.rolling(window=9).max()
            rsv = (close - low_9) / (high_9 - low_9) * 100
            rsv = rsv.fillna(50.0)

            k_val, d_val = 50.0, 50.0
            for r in rsv:
                k_val = (2 / 3) * k_val + (1 / 3) * r
                d_val = (2 / 3) * d_val + (1 / 3) * k_val

            # MACD (12, 26, 9)
            ema12 = close.ewm(span=12, adjust=False).mean()
            ema26 = close.ewm(span=26, adjust=False).mean()
            dif = ema12 - ema26
            macd = dif.ewm(span=9, adjust=False).mean()
            osc = dif - macd

            tech_map[code] = {
                "k": round(float(k_val), 1),
                "d": round(float(d_val), 1),
                "dif": round(float(dif.iloc[-1]), 2),
                "macd": round(float(macd.iloc[-1]), 2),
                "osc": round(float(osc.iloc[-1]), 2),
            }
        except Exception as e:
            print(f"[WARN] {code} 技術指標計算失敗: {e}")
    print(f"[INFO] 成功計算 KD/MACD 指標，共 {len(tech_map)} 檔")
    return tech_map

if __name__ == "__main__":
    main()
