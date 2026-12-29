import json
from datetime import datetime, timezone, timedelta
import requests
import yfinance as yf
import xml.etree.ElementTree as ET
from urllib.parse import quote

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
                    "date": data_date,
                }
        except Exception as e:
            print(f"[WARN] {name} ({ticker}) 抓取失敗: {e}")
    return result

def fetch_twse_institutional():
    """從今天往回找最多 7 天，確保 BFI82U（大盤）與 T86（個股）兩邊都有資料才採用該日期"""
    for days_back in range(7):
        target_date = (NOW - timedelta(days=days_back)).strftime("%Y%m%d")
        url_macro = f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json&dayDate={target_date}"
        url_t86 = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={target_date}&selectType=ALL&response=json"
        try:
            res_macro = requests.get(url_macro, timeout=15).json()
            if res_macro.get("stat") != "OK" or not res_macro.get("data"):
                continue

            # 多檢查一層：個股 T86 是否也已經公布了？
            res_t86 = requests.get(url_t86, timeout=15).json()
            if res_t86.get("stat") != "OK" or not res_t86.get("data"):
                print(f"[INFO] {target_date} 大盤已公布，但個股 T86 尚未公布，往回找前一個完整交易日...")
                continue

            print(f"[INFO] 成功確認 {target_date} 大盤與個股資料皆已完整公布")
            return {
                "status": "OK",
                "date": res_macro.get("date", target_date),
                "data": res_macro.get("data", []),
            }
        except Exception as e:
            print(f"[WARN] TWSE 完整交易日檢查 ({target_date}) 失敗: {e}")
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

def calc_streak(vals):
    if not vals or vals[0] == 0:
        return 0
    direction = 1 if vals[0] > 0 else -1
    count = 0
    for v in vals:
        if (direction == 1 and v > 0) or (direction == -1 and v < 0):
            count += 1
        else:
            break
    return count * direction

def fetch_streaks(target_date_str):
    """往回抓最多 15 個交易日，同時計算全市場『投信』與『實質外資』的連買/連賣天數"""
    base_dt = datetime.strptime(target_date_str, "%Y%m%d")
    trust_hist = {}
    real_f_hist = {}
    trading_days_found = 0

    for days_back in range(25):
        if trading_days_found >= 15:
            break
        d_str = (base_dt - timedelta(days=days_back)).strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={d_str}&selectType=ALL&response=json"
        try:
            res = requests.get(url, timeout=15).json()
            if res.get("stat") != "OK" or not res.get("data"):
                continue
            trading_days_found += 1
            sbl_day = fetch_twse_sbl(d_str)

            for row in res.get("data", []):
                code = row[0].strip()
                if not code.isdigit() or len(code) > 5:
                    continue
                trust_net = int(row[10].replace(",", "")) / 1000.0
                foreign_net = (int(row[4].replace(",", "")) + int(row[7].replace(",", ""))) / 1000.0
                sbl_chg = sbl_day.get(code, {}).get("sbl_net_chg", 0.0)
                real_f = foreign_net - sbl_chg

                trust_hist.setdefault(code, []).append(trust_net)
                real_f_hist.setdefault(code, []).append(real_f)
        except Exception as e:
            print(f"[WARN] TWSE streak ({d_str}) 抓取失敗: {e}")

    trust_streaks = {code: calc_streak(vals) for code, vals in trust_hist.items()}
    real_f_streaks = {code: calc_streak(vals) for code, vals in real_f_hist.items()}
    return trust_streaks, real_f_streaks

def fetch_twse_t86(target_date):
    """抓取全市場上市股三大法人、借券還券、連續買賣天數、當日收盤漲跌與 KD/MACD"""
    sbl_data = fetch_twse_sbl(target_date)
    price_data = fetch_twse_prices(target_date)
    tech_data = fetch_technicals()
    trust_streaks, real_f_streaks = fetch_streaks(target_date)
    url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={target_date}&selectType=ALL&response=json"
    stocks = {}
    try:
        res = requests.get(url, timeout=20).json()
        if res.get("stat") != "OK":
            return stocks
        for row in res.get("data", []):
            code = row[0].strip()
            if not code.isdigit() or len(code) > 5:
                continue

            foreign_net = (int(row[4].replace(",", "")) + int(row[7].replace(",", ""))) / 1000.0
            trust_net = int(row[10].replace(",", "")) / 1000.0
            dealer_net = int(row[11].replace(",", "")) / 1000.0
            total_net = int(row[-1].replace(",", "")) / 1000.0

            sbl = sbl_data.get(code, {})
            sbl_net_chg = sbl.get("sbl_net_chg", 0.0)
            sbl_return = sbl.get("sbl_return", 0.0)
            sbl_sell = sbl.get("sbl_sell", 0.0)
            real_foreign = round(foreign_net - sbl_net_chg, 1)

            p = price_data.get(code, {})

            stocks[code] = {
                "name": row[1].strip(),
                "close": p.get("close"),
                "change_pct": p.get("change_pct"),
                "foreign_lots": round(foreign_net, 1),
                "trust_lots": round(trust_net, 1),
                "trust_streak": trust_streaks.get(code, 0),
                "dealer_lots": round(dealer_net, 1),
                "total_lots": round(total_net, 1),
                "sbl_sell": sbl_sell,
                "sbl_return": sbl_return,
                "sbl_net_chg": sbl_net_chg,
                "real_foreign": real_foreign,
                "real_foreign_streak": real_f_streaks.get(code, 0),
                "tech": tech_data.get(code),
            }
        print(f"[INFO] 成功取得 {target_date} 全市場籌碼資料，共 {len(stocks)} 檔")
    except Exception as e:
        print(f"[WARN] TWSE T86 ({target_date}) 抓取失敗: {e}")
    return stocks

def fetch_news(limit_per_cat=6):
    """透過 Google News RSS 抓取財經、科技，並指定來源抓取 Yahoo 奇摩股市與數位時代"""
    queries = [
        ("finance", "台股 OR 美股 OR 財經 OR 外資"),
        ("finance", "site:tw.stock.yahoo.com"),
        ("tech", "半導體 OR 輝達 OR AI OR 台積電"),
        ("tech", "site:bnext.com.tw"),
    ]
    news_items = []
    seen_titles = set()

    for category, q in queries:
        url = f"https://news.google.com/rss/search?q={quote(q)}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        try:
            res = requests.get(url, timeout=15)
            if res.status_code != 200:
                continue
            root = ET.fromstring(res.content)
            count = 0
            for item in root.findall("./channel/item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub_date = (item.findtext("pubDate") or "").strip()
                source = (item.findtext("source") or "").strip()

                if not title or title in seen_titles:
                    continue
                seen_titles.add(title)
                news_items.append({
                    "category": category,
                    "title": title,
                    "source": source,
                    "pub_date": pub_date,
                    "link": link,
                })
                count += 1
                if count >= limit_per_cat:
                    break
        except Exception as e:
            print(f"[WARN] 新聞抓取失敗 ({q}): {e}")

    # 依發布時間粗略維持最新在前（若需要可再排序），這裡直接回傳
    print(f"[INFO] 成功取得新聞，共 {len(news_items)} 則")
    return news_items

def main():
    macro = fetch_twse_institutional()
    target_date = macro.get("date") if macro.get("status") == "OK" else NOW.strftime("%Y%m%d")
    stocks = fetch_twse_t86(target_date)

    payload = {
        "updated_at": NOW.strftime("%Y-%m-%d %H:%M:%S CST"),
        "twse_date": target_date,
        "markets": fetch_global_markets(),
        "twse_macro": macro,
        "twse_stocks": stocks,
        "news": fetch_news(),
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("data.json 更新完成:", payload["updated_at"])

if __name__ == "__main__":
    main()
