"""Fetch the latest TAIFEX/TWSE after-hours data for the TXO calculator and write market.js.

Sources (public, no login):
  margins  https://www.taifex.com.tw/cht/5/indexMargingDetail   (A/B/C values, TX/MTX/TMF)
  options  https://www.taifex.com.tw/cht/3/optDataDown          (TXO daily settlement per strike)
  futures  https://www.taifex.com.tw/cht/3/futDataDown          (TX daily settlement)
  index    https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST   (TAIEX daily close)
Usage: python update_market.py [out_dir]
"""
import datetime as dt, json, re, sys, time
from pathlib import Path
import requests

H = {"User-Agent": "Mozilla/5.0 (txo-calc daily updater)"}
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent


def get(url, method="GET", **kw):
    for i in range(3):  # TAIFEX is slow at times; retry before giving up
        try:
            r = requests.request(method, url, headers=H, timeout=150, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if i == 2:
                raise
            time.sleep(5)


def num(s):
    s = s.replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def margins():
    t = get("https://www.taifex.com.tw/cht/5/indexMargingDetail").text
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))
    out = {}
    names = {"TX": "臺股期貨", "MTX": "小型臺指", "TMF": "微型臺指期貨",
             "A": r"臺指選擇權風險保證金\(A\)值", "B": r"臺指選擇權風險保證金\(B\)值", "C": r"臺指選擇權風險保證金\(C\)值"}
    for key, pat in names.items():
        m = re.search(pat + r" ([\d,]+) ([\d,]+) ([\d,]+)", t)
        if not m:
            raise RuntimeError(f"margin row not found: {key}")
        out[key] = dict(zip(("clear", "maint", "init"), (int(x.replace(",", "")) for x in m.groups())))
    d = re.search(r"更新日期：\s*(\d{4}/\d{2}/\d{2})", t)
    out["date"] = d.group(1) if d else None
    return out


def csv_rows(url, commodity, day):
    d = day.strftime("%Y/%m/%d")
    r = get(url, method="POST", data={"down_type": "1", "commodity_id": commodity, "commodity_id2": "",
                                      "queryStartDate": d, "queryEndDate": d})
    text = r.content.decode("big5", errors="replace")
    lines = [l.split(",") for l in text.splitlines() if l.count(",") > 10]
    return lines[1:] if lines and lines[0][0].startswith("交易日期") else []


def latest_trading_day():
    day = dt.date.today()
    for _ in range(10):
        if day.weekday() < 5:
            rows = csv_rows("https://www.taifex.com.tw/cht/3/optDataDown", "TXO", day)
            # before ~15:00 today's file already holds night-session rows but no regular-session settlement yet
            if chain(rows):
                return day, rows
        day -= dt.timedelta(days=1)
    raise RuntimeError("no TXO data in the last 10 days")


def chain(rows):
    # columns: 0 date,1 contract,2 expiry code,3 strike,4 call/put,... 10 settle,11 OI,... 17 session,20 expiry date
    exp = {}
    for c in rows:
        if c[17].strip() != "一般":
            continue
        settle = num(c[10])
        if not settle:
            continue
        code, k = c[2].strip(), num(c[3])
        e = exp.setdefault(code, {"code": code, "expiry": c[20].strip(), "strikes": {}})
        s = e["strikes"].setdefault(k, {"k": k})
        side = "c" if c[4].strip() == "買權" else "p"
        s[side] = settle
        s[side + "oi"] = int(num(c[11]) or 0)
    out = []
    for e in sorted(exp.values(), key=lambda e: e["expiry"]):
        ks = [s for s in sorted(e["strikes"].values(), key=lambda s: s["k"]) if "c" in s and "p" in s]
        if ks:
            out.append({"code": e["code"], "expiry": e["expiry"], "strikes": ks})
    return out


def futures(day):
    rows = csv_rows("https://www.taifex.com.tw/cht/3/futDataDown", "TX", day)
    near = sorted((c for c in rows if c[17].strip() == "一般" and num(c[10]) and "/" not in c[2]),
                  key=lambda c: c[2].strip())
    return {"code": near[0][2].strip(), "settle": num(near[0][10])} if near else None


def taiex(day):
    r = get(f"https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={day:%Y%m%d}&response=json")
    try:
        j = r.json()
    except ValueError:
        print("TWSE returned non-JSON:", r.status_code, r.text[:300])
        return None
    if not j.get("data"):
        print("TWSE returned no data:", str(j)[:300])
    best = None
    for row in j.get("data", []):
        y, m, d = (int(x) for x in row[0].split("/"))
        rd = dt.date(y + 1911, m, d)  # ROC calendar
        if rd <= day:
            best = {"date": rd.isoformat(), "close": num(row[4])}
    return best


def main():
    day, rows = latest_trading_day()
    data = {
        "generated": dt.datetime.now().isoformat(timespec="minutes"),
        "tradeDate": day.isoformat(),
        "index": taiex(day),
        "futures": futures(day),
        "margin": margins(),
        "chain": chain(rows),
    }
    assert data["chain"], f"no TXO settlement rows for {day} ({len(rows)} raw rows), market.js not written"
    assert data["index"], f"no TAIEX close for {day} from TWSE, market.js not written"
    # a script file (not fetched JSON) so the page also works when opened straight from disk
    p = OUT / "market.js"
    p.write_text("window.MARKET=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"ok {p} trade={day} index={data['index']['close']} expiries={len(data['chain'])} "
          f"A={data['margin']['A']['init']} margin_date={data['margin']['date']} bytes={p.stat().st_size}")


if __name__ == "__main__":
    main()
