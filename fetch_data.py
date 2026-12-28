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

def fetch_twse_sbl(date_str):
    """抓取 TWSE 信用額度總量管制餘額表 (TWT93U)，取得借券賣出與還券數據（單位：張）"""
    url = f"https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={date_str}&response=json"
    sbl_map = {}
    try:
        res = requests.get(url, timeout=20).json()
        if res.get("stat") != "OK":
            return sbl_map
        for row in res.get("data", []):
            code = row[0].strip()
            try:
                sbl_prev = int(row[8].replace(",", "")) / 1000.0
                sbl_sell = int(row[9].replace(",", "")) / 1000.0
                sbl_return = int(row[10].replace(",", "")) / 1000.0
                sbl_bal = int(row[12].replace(",", "")) / 1000.0
                sbl_map[code] = {
                    "sbl_sell": round(sbl_sell, 1),
                    "sbl_return": round(sbl_return, 1),
                    "sbl_net_chg": round(sbl_bal - sbl_prev, 1),
                    "sbl_balance": round(sbl_bal, 1),
                }
            except (ValueError, IndexError):
                continue
    except Exception as e:
        print(f"[WARN] TWSE TWT93U ({date_str}) 抓取失敗: {e}")
    return sbl_map

def fetch_twse_t86(target_date, watch_list=("2330", "3037", "2317", "2308", "2454")):
    """依照指定的最新交易日抓取個股三大法人買賣超，並合併借券還券計算外資實質買賣"""
    sbl_data = fetch_twse_sbl(target_date)
    url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={target_date}&selectType=ALL&response=json"
    stocks = {}
    try:
        res = requests.get(url, timeout=20).json()
        if res.get("stat") != "OK":
            return stocks
        for row in res.get("data", []):
            code = row[0].strip()
            if code in watch_list:
                foreign_net = (int(row[4].replace(",", "")) + int(row[7].replace(",", ""))) / 1000.0
                trust_net = int(row[10].replace(",", "")) / 1000.0
                dealer_net = int(row[11].replace(",", "")) / 1000.0
                total_net = int(row[-1].replace(",", "")) / 1000.0

                sbl = sbl_data.get(code, {})
                sbl_net_chg = sbl.get("sbl_net_chg", 0.0)
                sbl_return = sbl.get("sbl_return", 0.0)
                sbl_sell = sbl.get("sbl_sell", 0.0)
                real_foreign = round(foreign_net + sbl_net_chg, 1)

                stocks[code] = {
                    "name": row[1].strip(),
                    "foreign_lots": round(foreign_net, 1),
                    "trust_lots": round(trust_net, 1),
                    "dealer_lots": round(dealer_net, 1),
                    "total_lots": round(total_net, 1),
                    "sbl_sell": sbl_sell,
                    "sbl_return": sbl_return,
                    "sbl_net_chg": sbl_net_chg,
                    "real_foreign": real_foreign,
                }
        print(f"[INFO] 成功取得 {target_date} 個股籌碼資料，共 {len(stocks)} 檔")
    except Exception as e:
        print(f"[WARN] TWSE T86 ({target_date}) 抓取失敗: {e}")
    return stocks

def main():
    macro = fetch_twse_institutional()
    target_date = macro.get("date") if macro.get("status") == "OK" else NOW.strftime("%Y%m%d")
    stocks = fetch_twse_t86(target_date)

    payload = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S CST"),
        "markets": fetch_global_markets(),
        "twse_macro": macro,
        "twse_stocks": stocks,
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("data.json 更新完成:", payload["updated_at"])

if __name__ == "__main__":
    main()
