import json
from datetime import datetime, timezone, timedelta
import requests
import yfinance as yf

TW_TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TW_TZ)

# 1. 全球資產、匯率、美債與期指對照表
SYMBOLS = {
    "USD/TWD": "TWD=X",
    "JPY/TWD": "JPYTWD=X",
    "US6M": "^IRX",     # 美國短債近似參考
    "US2Y": "2YY=F",    # 2年期美債殖利率期貨
    "US5Y": "^FVX",
    "US10Y": "^TNX",
    "US20Y": "^TYX",    # 20-30年期長債參考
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
    """抓取台股大盤三大法人買賣金額 (BFI82U)"""
    date_str = NOW.strftime("%Y%m%d")
    url = f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json&dayDate={date_str}"
    try:
        res = requests.get(url, timeout=15).json()
        if res.get("stat") != "OK":
            return {"status": "non_trading_day_or_not_updated", "data": []}
        return {"status": "OK", "date": res.get("date"), "data": res.get("data", [])}
    except Exception as e:
        print(f"[WARN] TWSE BFI82U 抓取失敗: {e}")
        return {"status": "error", "data": []}

def fetch_twse_t86(watch_list=("2330", "3037", "2317", "2308", "2454")):
    """抓取指定個股三大法人買賣超股數並換算為張 (T86)"""
    date_str = NOW.strftime("%Y%m%d")
    url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={date_str}&selectType=ALL&response=json"
    stocks = {}
    try:
        res = requests.get(url, timeout=20).json()
        if res.get("stat") != "OK":
            return stocks
        for row in res.get("data", []):
            code = row[0].strip()
            if code in watch_list:
                # 避免重複加總：直接分別取外陸資與外資自營商合併（單位：股 -> 除以 1000 為張）
                foreign_net = int(row[4].replace(",", "")) + int(row[7].replace(",", ""))
                trust_net = int(row[10].replace(",", ""))
                dealer_net = int(row[11].replace(",", ""))
                total_net = int(row[-1].replace(",", ""))
                stocks[code] = {
                    "name": row[1].strip(),
                    "foreign_lots": round(foreign_net / 1000, 1),
                    "trust_lots": round(trust_net / 1000, 1),
                    "dealer_lots": round(dealer_net / 1000, 1),
                    "total_lots": round(total_net / 1000, 1),
                }
    except Exception as e:
        print(f"[WARN] TWSE T86 抓取失敗: {e}")
    return stocks

def main():
    payload = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S CST"),
        "markets": fetch_global_markets(),
        "twse_macro": fetch_twse_institutional(),
        "twse_stocks": fetch_twse_t86(),
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("data.json 更新完成:", payload["updated_at"])

if __name__ == "__main__":
    main()
