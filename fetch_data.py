import json
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import requests
import numpy as np
import pandas as pd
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
    """抓取全球市場指標（Yahoo Finance），並以 CNBC 近即時 OTC 美債覆蓋美債欄位"""
    result = {}
    for name, ticker in SYMBOLS.items():
        try:
            hist = yf.Ticker(ticker).history(period="5d")
            if len(hist) >= 2:
                close = float(hist["Close"].iloc[-1])
                prev = float(hist["Close"].iloc[-2])
                pct = ((close - prev) / prev) * 100
                data_date = hist.index[-1].strftime("%Y-%m-%d")
                result[name] = {
                    "price": round(close, 4 if "TWD" in name else 2),
                    "change_pct": round(pct, 2),
                    "date": data_date,
                }
        except Exception as e:
            print(f"[WARN] {name} ({ticker}) 抓取失敗: {e}")

    # 透過 CNBC 抓取近即時 OTC 美債殖利率（成功時覆蓋 Yahoo 備援）
    try:
        cnbc_url = (
            "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
            "?symbols=US6M|US2Y|US5Y|US10Y|US20Y&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json"
        )
        res = requests.get(cnbc_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if res.status_code == 200:
            quotes = res.json().get("FormattedQuoteResult", {}).get("FormattedQuote", [])
            for q in quotes:
                sym = q.get("symbol")
                raw_last = str(q.get("last", "")).replace("%", "").strip()
                raw_pct = str(q.get("change_pct", "")).replace("%", "").strip()
                if not sym or not raw_last:
                    continue
                try:
                    price = float(raw_last)
                    pct = float(raw_pct) if raw_pct else 0.0
                except ValueError:
                    continue
                last_time = str(q.get("last_time", ""))
                date_str = last_time[:10] if len(last_time) >= 10 else NOW.strftime("%Y-%m-%d")
                result[sym] = {
                    "price": round(price, 3),
                    "change_pct": round(pct, 2),
                    "date": date_str,
                }
    except Exception as e:
        print(f"[WARN] CNBC OTC 美債抓取失敗（沿用 Yahoo 備援）: {e}")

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


def calc_tech_indicators(df: pd.DataFrame):
    """計算 KD(9,3,3)、RSI(14)、MACD(12,26,9)、5MA/20MA、底部出量與線柱底背離"""
    if df is None or len(df) < 45:
        return None

    df = df.copy()
    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    vol = df["Volume"].astype(float)

    # 1. 均線 (5MA, 20MA) 與月線乖離率
    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    bias20 = (close - ma20) / ma20 * 100

    # 2. 成交量比 (對比 20 日均量)
    vol_ma20 = vol.rolling(20).mean()
    vol_ratio = vol / vol_ma20.replace(0, np.nan)

    # 3. KD (9, 3, 3)
    low9 = low.rolling(9).min()
    high9 = high.rolling(9).max()
    rsv = ((close - low9) / (high9 - low9).replace(0, np.nan) * 100).fillna(50.0)
    k_vals, d_vals = [], []
    k, d = 50.0, 50.0
    for r in rsv:
        k = k * (2 / 3) + r * (1 / 3)
        d = d * (2 / 3) + k * (1 / 3)
        k_vals.append(k)
        d_vals.append(d)
    k_series = pd.Series(k_vals, index=df.index)
    d_series = pd.Series(d_vals, index=df.index)

    # 4. RSI (14) — Wilder 平滑法
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi14 = (100 - (100 / (1 + rs))).fillna(50.0)

    # 5. MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    dif = ema12 - ema26
    macd = dif.ewm(span=9, adjust=False).mean()
    osc = dif - macd

    # 最新一日數值
    c_now = float(close.iloc[-1])
    k_now = float(k_series.iloc[-1])
    d_now = float(d_series.iloc[-1])
    rsi_now = float(rsi14.iloc[-1])
    dif_now = float(dif.iloc[-1])
    macd_now = float(macd.iloc[-1])
    osc_now = float(osc.iloc[-1])
    ma5_now = float(ma5.iloc[-1])
    ma20_now = float(ma20.iloc[-1])
    bias20_now = float(bias20.iloc[-1])
    vr_now = float(vol_ratio.iloc[-1]) if pd.notna(vol_ratio.iloc[-1]) else 1.0

    # --- 底部買訊條件判讀 ---
    kd_low = k_now <= 30
    rsi_low = rsi_now <= 35
    in_bottom_zone = (c_now <= ma20_now * 1.03) or (c_now <= float(low.iloc[-20:].min()) * 1.10)

    # 近 3 個交易日內是否出現 >= 1.5 倍 20 日均量
    recent_max_vr = float(vol_ratio.iloc[-3:].max()) if pd.notna(vol_ratio.iloc[-3:].max()) else 1.0
    bottom_vol_surge = in_bottom_zone and (recent_max_vr >= 1.5)

    # MACD 底背離（前波 13~40 日前 vs 近 12 日低點）
    prev_slice = slice(-40, -12)
    curr_slice = slice(-12, None)
    price_new_or_near_low = float(low.iloc[curr_slice].min()) <= float(low.iloc[prev_slice].min()) * 1.03
    dif_div = (
        price_new_or_near_low
        and (float(dif.iloc[prev_slice].min()) < 0)
        and (float(dif.iloc[curr_slice].min()) > float(dif.iloc[prev_slice].min()))
    )
    osc_div = (
        price_new_or_near_low
        and (float(osc.iloc[prev_slice].min()) < 0)
        and (float(osc.iloc[curr_slice].min()) > float(osc.iloc[prev_slice].min()))
    )

    above_ma5 = c_now >= ma5_now
    above_ma20 = c_now >= ma20_now

    # 組合顯示標籤
    tags = []
    if (kd_low or rsi_low) and (dif_div or osc_div) and (bottom_vol_surge or above_ma5):
        tags.append("🎯 底部買訊")

    if dif_div and osc_div:
        tags.append("🔥 線柱雙背離")
    elif osc_div:
        tags.append("柱體背離")
    elif dif_div:
        tags.append("DIF背離")

    if bottom_vol_surge:
        tags.append(f"📊 底部出量({recent_max_vr:.1f}x)")

    if kd_low and k_now > d_now:
        tags.append("KD低金叉")
    elif kd_low:
        tags.append("KD低檔")

    if rsi_low:
        tags.append("RSI低檔")

    if in_bottom_zone and above_ma5:
        tags.append("站上5MA")

    return {
        "k": round(k_now, 1),
        "d": round(d_now, 1),
        "rsi": round(rsi_now, 1),
        "dif": round(dif_now, 2),
        "macd": round(macd_now, 2),
        "osc": round(osc_now, 2),
        "ma5": round(ma5_now, 1),
        "ma20": round(ma20_now, 1),
        "bias20": round(bias20_now, 1),
        "vol_ratio": round(vr_now, 2),
        "above_ma5": above_ma5,
        "above_ma20": above_ma20,
        "tags": tags,
    }


def fetch_technicals(tech_list=("2330", "3037", "2317", "2308", "2454", "2059", "3008", "2383", "2368")):
    """透過 yfinance 計算指定個股的完整技術指標與底部買訊"""
    tech_map = {}
    for code in tech_list:
        try:
            df = yf.Ticker(f"{code}.TW").history(period="6mo")
            res = calc_tech_indicators(df)
            if res:
                tech_map[code] = res
        except Exception as e:
            print(f"[WARN] {code} 技術指標計算失敗: {e}")
    print(f"[INFO] 成功計算進階技術指標（KD/RSI/MACD背離/均線/量能），共 {len(tech_map)} 檔")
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
    """往回抓最多 15 個交易日，計算全市場『投信』與『外資（表列）』的連買/連賣天數"""
    base_dt = datetime.strptime(target_date_str, "%Y%m%d")
    trust_hist = {}
    foreign_hist = {}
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

            for row in res.get("data", []):
                code = row[0].strip()
                if not code.isdigit() or len(code) > 5:
                    continue
                trust_net = int(row[10].replace(",", "")) / 1000.0
                foreign_net = (int(row[4].replace(",", "")) + int(row[7].replace(",", ""))) / 1000.0

                trust_hist.setdefault(code, []).append(trust_net)
                foreign_hist.setdefault(code, []).append(foreign_net)
        except Exception as e:
            print(f"[WARN] TWSE streak ({d_str}) 抓取失敗: {e}")

    trust_streaks = {code: calc_streak(vals) for code, vals in trust_hist.items()}
    foreign_streaks = {code: calc_streak(vals) for code, vals in foreign_hist.items()}
    return trust_streaks, foreign_streaks


def fetch_twse_t86(target_date):
    """抓取全市場上市股三大法人、借券還券、連續買賣天數、當日收盤漲跌與進階技術指標"""
    sbl_data = fetch_twse_sbl(target_date)
    price_data = fetch_twse_prices(target_date)
    tech_data = fetch_technicals()
    trust_streaks, foreign_streaks = fetch_streaks(target_date)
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

            p = price_data.get(code, {})
            f_streak = foreign_streaks.get(code, 0)

            stocks[code] = {
                "name": row[1].strip(),
                "close": p.get("close"),
                "change_pct": p.get("change_pct"),
                "foreign_lots": round(foreign_net, 1),
                "foreign_streak": f_streak,
                "trust_lots": round(trust_net, 1),
                "trust_streak": trust_streaks.get(code, 0),
                "dealer_lots": round(dealer_net, 1),
                "total_lots": round(total_net, 1),
                "sbl_sell": sbl_sell,
                "sbl_return": sbl_return,
                "sbl_net_chg": sbl_net_chg,
                "tech": tech_data.get(code),
            }
        print(f"[INFO] 成功取得 {target_date} 全市場籌碼資料，共 {len(stocks)} 檔")
    except Exception as e:
        print(f"[WARN] TWSE T86 ({target_date}) 抓取失敗: {e}")
    return stocks


def parse_pub_ts(pub_date_str):
    try:
        return parsedate_to_datetime(pub_date_str).timestamp()
    except Exception:
        return 0.0


def fetch_news(limit_per_cat=6):
    """透過 Google News RSS 抓取 24 小時內財經、科技、Yahoo 股市與數位時代最新快訊，並依時間排序"""
    queries = [
        ("finance", "(台股 OR 美股 OR 財經 OR 外資) when:1d"),
        ("finance", "site:tw.stock.yahoo.com when:1d"),
        ("tech", "(半導體 OR 輝達 OR AI OR 台積電) when:1d"),
        ("tech", "site:bnext.com.tw when:1d"),
    ]
    news_items = []
    seen_titles = set()

    for category, q in queries:
        url = f"https://news.google.com/rss/search?q={quote(q)}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        try:
            res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            if res.status_code != 200:
                continue
            root = ET.fromstring(res.content)
            parsed = []
            for item in root.findall("./channel/item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub_date = (item.findtext("pubDate") or "").strip()
                source = (item.findtext("source") or "").strip()
                if not title:
                    continue
                parsed.append({
                    "category": category,
                    "title": title,
                    "source": source,
                    "pub_date": pub_date,
                    "link": link,
                    "_ts": parse_pub_ts(pub_date),
                })

            parsed.sort(key=lambda x: x["_ts"], reverse=True)
            count = 0
            for item in parsed:
                if item["title"] in seen_titles:
                    continue
                seen_titles.add(item["title"])
                news_items.append(item)
                count += 1
                if count >= limit_per_cat:
                    break
        except Exception as e:
            print(f"[WARN] 新聞抓取失敗 ({q}): {e}")

    news_items.sort(key=lambda x: x["_ts"], reverse=True)
    for item in news_items:
        item.pop("_ts", None)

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
