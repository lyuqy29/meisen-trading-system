#!/usr/bin/env python3
"""梅森交易体系 · 看板引擎（只依赖标准库）。

把 meisen-trading-system 的判断口径做成看板接口：
  overview()      三大指数均线三态 + 三天不新低 + 时机结论
  sectors(top)     板块持续性（今日/5日/20日/均线/涨跌家数）
  stock(code)      个股位置判断（均线三态、距 MA20、买点候选、止损建议）
  intraday(code)   日内做T：分时价格/均价、大盘同步、急跌急涨信号、当日最强 T 机会
  plan()           交易计划解析（plans/*.md）+ 实时触发状态

口径来源：meisen-trading-system/references/03-timing.md、07-buy-points.md、
10-ma-trend.md、12-bottom.md、15-checklist.md。
"""
from __future__ import annotations

import datetime
import json
import os
import re
import statistics as st
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TX = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{n},qfq"
SINA = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
        "?symbol={sym}&scale=240&ma=no&datalen={n}")
PROXY = ("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
         "?param={sym},day,,,{n},qfq&_var=kline_dayqfq")
EM_LIST = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz={pz}&po=1&np=1&fltt=2&invt=2"
           "&fid=f3&fs={fs}&fields=f12,f14,f3,f104,f105,f109,f24,f62,f128")
EM_LIST2 = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz={pz}&po=1&np=1&fltt=2&invt=2"
            "&fid={fid}&fs={fs}&fields={fields}")
EM_K = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}&klt=101&fqt=1"
        "&beg=0&end=20500101&lmt={n}&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57")

INDEX = {"上证": "sh000001", "深成": "sz399001", "创业板": "sz399006",
         "科创50": "sh000688", "沪深300": "sh000300"}

_TTL = 300
_cache: dict[str, tuple[float, dict]] = {}
_NAMES: dict[str, str] = {}
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SECTORS_CACHE = os.path.join(DATA, "ms_sectors.json")
POSITIONS = os.path.join(DATA, "positions.json")
MS_PLANS = os.path.join(DATA, "ms_plans.json")


class DataError(RuntimeError):
    pass


def _get(url: str, ref: str = "https://gu.qq.com/", tries: int = 3, timeout: int = 20) -> dict:
    last: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": ref})
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.8 * (i + 1))
    raise DataError(f"行情获取失败（{type(last).__name__}），请稍后重试")


def _em_list(fs: str, fields: str, pz: int = 100, fid: str = "f3") -> list[dict]:
    d = _get(EM_LIST2.format(pz=pz, fid=fid, fs=fs, fields=fields),
             "https://quote.eastmoney.com/", tries=3)
    return (d.get("data") or {}).get("diff") or []


# 东财列表不可用时的兜底股票池（成交活跃、覆盖面广）
FALLBACK_UNIVERSE = [
    "600519", "300750", "601318", "600036", "601985", "688981", "688347", "688172",
    "600900", "601288", "601988", "601398", "600030", "000858", "002594", "601127",
    "600276", "603259", "002415", "300059", "300124", "601012", "600438", "002466",
    "601899", "600547", "000630", "600111", "002460", "300274", "688111", "688041",
    "000001", "600000", "601166", "601658", "601088", "600028", "601857", "600585",
]


def _cached(key: str, fn, ttl: int = _TTL):
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (now, val)
    return val


def _hk_symbol(base: str) -> str:
    b = (base or "").strip()
    if not b.isdigit() or not (1 <= len(b) <= 5):
        raise DataError("港股代码格式不对，请写成 hk00700 或 00700")
    return "hk" + b.zfill(5)


def is_hk(sym_or_code: str) -> bool:
    s = str(sym_or_code or "").strip().lower()
    return s.startswith("hk") or (s.isdigit() and len(s) == 5 and s.startswith("0"))


def symbol_of(code: str) -> str:
    code = str(code).strip().lower().replace(" ", "").replace(".", "")
    if code.endswith("hk") and code[:-2].isdigit():      # 0700.hk
        return _hk_symbol(code[:-2])
    if code.startswith("hk") and code[2:].isdigit():
        return _hk_symbol(code[2:])
    if code.isdigit() and len(code) == 5 and code.startswith("0"):
        return _hk_symbol(code)
    if code[:2] in ("sh", "sz", "bj"):
        code = code[2:]
    if len(code) != 6 or not code.isdigit():
        raise DataError("代码格式不对，试试 6 位 A 股代码（600519）或港股（hk00700）")
    if code.startswith(("60", "68", "90", "51", "58")):
        return "sh" + code
    if code.startswith(("00", "30", "20", "15", "16", "39")):
        return "sz" + code
    if code.startswith(("43", "83", "87", "92")):
        return "bj" + code
    raise DataError("代码格式不对，试试 6 位 A 股代码（600519）或港股（hk00700）")


def kline(sym: str, n: int = 130, tries: int = 3, timeout: int = 20) -> list[dict]:
    """日K：腾讯 ifzq → 新浪 → 腾讯 proxy 三级兜底（单源被限流时仍能出数）。"""
    errors = []
    # 1) 腾讯 ifzq（最快）
    try:
        d = _get(TX.format(sym=sym, n=n), tries=tries, timeout=timeout)
        node = (d.get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day") or []
        if rows:
            qt = (node.get("qt") or {}).get(sym) or []
            if len(qt) > 1 and qt[1]:
                _NAMES[sym] = str(qt[1])
            return [{"date": r[0], "open": float(r[1]), "close": float(r[2]),
                     "high": float(r[3]), "low": float(r[4]), "vol": float(r[5])} for r in rows]
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ifzq:{type(exc).__name__}")
    # 2) 新浪
    try:
        d = _get(SINA.format(sym=sym, n=n), "https://finance.sina.com.cn/", tries=1, timeout=timeout)
        if isinstance(d, list) and d:
            return [{"date": r["day"], "open": float(r["open"]), "close": float(r["close"]),
                     "high": float(r["high"]), "low": float(r["low"]),
                     "vol": float(r.get("volume") or 0)} for r in d]
    except Exception as exc:  # noqa: BLE001
        errors.append(f"sina:{type(exc).__name__}")
    # 3) 腾讯 proxy（慢，但通常可用）
    try:
        raw = urllib.request.urlopen(urllib.request.Request(
            PROXY.format(sym=sym, n=n), headers={"User-Agent": UA, "Referer": "https://gu.qq.com/"}),
            timeout=max(timeout, 30)).read().decode("utf-8", "ignore")
        d = json.loads(raw.split("=", 1)[1] if raw.startswith("kline_dayqfq=") else raw)
        node = (d.get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day") or []
        if rows:
            return [{"date": r[0], "open": float(r[1]), "close": float(r[2]),
                     "high": float(r[3]), "low": float(r[4]), "vol": float(r[5])} for r in rows]
    except Exception as exc:  # noqa: BLE001
        errors.append(f"proxy:{type(exc).__name__}")
    raise DataError("行情源都被限流了（" + ", ".join(errors) + "），请稍后重试")


def _ma(vals: list[float], n: int) -> float | None:
    return sum(vals[-n:]) / n if len(vals) >= n else None


def ma_state(closes: list[float]) -> str:
    m5, m10, m20 = _ma(closes, 5), _ma(closes, 10), _ma(closes, 20)
    if None in (m5, m10, m20):
        return "数据不足"
    if m5 > m10 > m20 and closes[-1] > m5:
        return "多头排列"
    if m5 < m10 < m20 and closes[-1] < m5:
        return "空头排列"
    if (max(m5, m10, m20) - min(m5, m10, m20)) / m20 < 0.015:
        return "均线粘合"
    return "缠绕"


def summarize(rows: list[dict]) -> dict:
    c = [r["close"] for r in rows]
    v = [r["vol"] for r in rows]
    lows = [r["low"] for r in rows]
    m5, m10, m20 = _ma(c, 5), _ma(c, 10), _ma(c, 20)
    ret = lambda k: round((c[-1] / c[-1 - k] - 1) * 100, 2) if len(c) > k else None  # noqa: E731
    vol5 = st.mean(v[-6:-1]) if len(v) > 6 else None
    swing = min(lows[-10:])
    no_new_low = 0
    for lw in reversed(lows):
        if lw > swing:
            no_new_low += 1
        else:
            break
    return {
        "date": rows[-1]["date"], "close": round(c[-1], 2),
        "ret1": ret(1), "ret5": ret(5), "ret20": ret(20), "ret60": ret(60),
        "ma5": round(m5, 2) if m5 else None,
        "ma10": round(m10, 2) if m10 else None,
        "ma20": round(m20, 2) if m20 else None,
        "state": ma_state(c),
        "dist_ma20": round((c[-1] / m20 - 1) * 100, 2) if m20 else None,
        "dist_ma5": round((c[-1] / m5 - 1) * 100, 2) if m5 else None,
        "vol_ratio": round(v[-1] / vol5, 2) if vol5 else None,
        "high20": round(max(c[-20:]), 2), "low20": round(min(c[-20:]), 2),
        "swing_low": round(swing, 2), "no_new_low": no_new_low,
        "bars": len(c),
    }


# ---------------------------------------------------------------- 时机
def _timing_verdict(rows: dict[str, dict]) -> dict:
    down = sum(1 for s in rows.values() if s["state"] == "空头排列")
    up = sum(1 for s in rows.values() if s["state"] == "多头排列")
    confirm = sum(1 for s in rows.values() if s["no_new_low"] >= 3)
    if down >= 3:
        level, text = "defense", "防守：三大指数同时朝下，只允许试仓或空仓"
    elif up >= 3:
        level, text = "attack", "进攻：多指数共振向上，可提高仓位"
    elif confirm >= 2:
        level, text = "probe", "试探：已出现三天不新低，可小仓试错（1/6~1/5）"
    else:
        level, text = "wait", "观望：方向未明，等三天不新低或均线联合朝上"
    return {"level": level, "text": text, "down": down, "up": up, "confirm": confirm}


def overview() -> dict:
    def build():
        rows = {}
        for name, sym in INDEX.items():
            try:
                rows[name] = summarize(kline(sym, 90))
            except DataError:
                rows[name] = {"state": "数据缺失", "close": None, "ret1": None,
                              "ret5": None, "ret20": None, "dist_ma20": None,
                              "no_new_low": 0, "swing_low": None, "ma20": None, "date": "—"}
        return {"indices": rows, "verdict": _timing_verdict(rows),
                "asof": next((r["date"] for r in rows.values() if r.get("date") != "—"), "—")}
    return _cached("overview", build)


# ---------------------------------------------------------------- 板块
def _sectors() -> dict:
    """板块持续性（列表口径）：今日 / 5日 / 60日 / 涨跌家数 / 领涨 / 主力净额。

    说明：东财板块 K 线接口在当前网络下常被重置（RemoteDisconnected），
    因此 20 日与均线状态暂不提供，界面标注为「—」，避免伪造数据。
    成功结果落盘 data/ms_sectors.json，接口异常时回退到上次快照（stale=True）。
    """
    d = _get(EM_LIST.format(pz=500, fs="m:90+t:2"), "https://quote.eastmoney.com/", tries=2)
    items = (d.get("data") or {}).get("diff") or []
    if not items:
        raise DataError("板块列表为空")
    rows = []
    for it in items:
        up, dn = it.get("f104") or 0, it.get("f105") or 0
        rows.append({
            "name": it.get("f14") or "—", "code": it.get("f12") or "",
            "today": it.get("f3"), "ret5": it.get("f109"), "ret20": None,
            "ret60": it.get("f24"), "dist_ma20": None, "state": "—",
            "up": up, "dn": dn,
            "ratio": round(up / (up + dn) * 100, 0) if (up + dn) else None,
            "lead": it.get("f128"), "flow": it.get("f62"),
        })
    rows.sort(key=lambda r: r["ret5"] if r["ret5"] is not None else -99, reverse=True)
    data = {"rows": rows[:24], "asof": time.strftime("%Y-%m-%d %H:%M"), "stale": False,
            "note": "20日/均线状态因板块K线接口受限暂缺"}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(SECTORS_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return data


def _sectors_cached_file() -> dict:
    try:
        with open(SECTORS_CACHE, encoding="utf-8") as f:
            d = json.load(f)
            d["stale"] = True
            return d
    except Exception:  # noqa: BLE001
        return {"rows": [], "asof": "—", "stale": True, "note": "板块数据暂时取不到，稍后重试"}


def sectors() -> dict:
    try:
        return _cached("sectors", _sectors, ttl=600)
    except Exception:  # noqa: BLE001
        return _sectors_cached_file()


# ---------------------------------------------------------------- 个股
def stock(code: str) -> dict:
    sym = symbol_of(code)
    key = f"stock:{sym}"
    return _cached(key, lambda: _stock(sym), ttl=120)


def _stock(sym: str) -> dict:
    rows = kline(sym, 130)
    s = summarize(rows)
    closes = [r["close"] for r in rows]
    # 名称：从腾讯实时行情取
    name = _NAMES.get(sym, sym)

    idx = overview()
    sh = idx["indices"].get("上证") or {}
    idx_ret20 = sh.get("ret20")
    idx_ret1 = sh.get("ret1")

    # 位置判断（07-buy-points / 10-ma-trend）
    d20 = s["dist_ma20"]
    if s["state"] == "空头排列":
        zone, tone = "趋势朝下 · 不做", "bad"
    elif d20 is None:
        zone, tone = "数据不足", "dim"
    elif d20 > 10:
        zone, tone = "双涨追高区 · 等回踩", "warn"
    elif d20 > 4:
        zone, tone = "趋势中段 · 只做回踩", "warn"
    elif d20 >= -2:
        zone, tone = "回踩区 · 可试仓", "good"
    elif d20 >= -6:
        zone, tone = "破位观察 · 不接刀", "warn"
    else:
        zone, tone = "深跌区 · 等企稳", "bad"

    # 买点候选（三大买点）
    signals = []
    if idx_ret1 is not None and s["ret1"] is not None and idx_ret1 < 0 and s["ret1"] < -0.5 \
            and s["state"] in ("多头排列", "均线粘合", "缠绕"):
        signals.append("双杀买点（大盘+个股同步杀跌）")
    if idx_ret20 is not None and s["ret20"] is not None and idx_ret20 < 0 < s["ret20"]:
        signals.append("当弱不弱（大盘 20 日下跌，个股逆势走强）")
    if s["state"] == "多头排列" and d20 is not None and -2 <= d20 <= 4:
        signals.append("回踩买点（多头排列回踩 MA20 附近）")
    if s["no_new_low"] >= 3 and s["state"] != "空头排列":
        signals.append("三天不新低（抄底结构，确定性偏低）")
    if s["state"] == "均线粘合" and s["ret5"] and s["ret5"] > 0:
        signals.append("均线粘合后向上（变盘向上）")

    # 止损（04-stop-loss：定线 -15% 与结构位取先到者）
    stop_struct = s["ma20"]
    stop_line = round(s["close"] * 0.85, 2)
    stop = max(v for v in (stop_struct, stop_line) if v) if stop_struct else stop_line

    # 仓位建议（05-position + 06-pickup-law）
    if tone == "good" and signals:
        cap, cap_note = "1/5", "可试仓，盈利后再加"
    elif tone == "good":
        cap, cap_note = "1/6", "只能小仓试错"
    elif tone == "warn" and s["state"] == "多头排列":
        cap, cap_note = "0", "等回踩到 MA20 附近再看"
    else:
        cap, cap_note = "0", "当前不满足体系买点"

    return {
        "code": sym[2:], "name": name, "date": s["date"], "close": s["close"],
        "state": s["state"], "zone": zone, "tone": tone,
        "ret1": s["ret1"], "ret5": s["ret5"], "ret20": s["ret20"],
        "dist_ma20": d20, "dist_ma5": s["dist_ma5"], "vol_ratio": s["vol_ratio"],
        "ma5": s["ma5"], "ma10": s["ma10"], "ma20": s["ma20"],
        "high20": s["high20"], "low20": s["low20"], "no_new_low": s["no_new_low"],
        "signals": signals, "stop": stop, "stop_line": stop_line, "stop_struct": stop_struct,
        "stop_pct": round((stop / s["close"] - 1) * 100, 2),
        "cap": cap, "cap_note": cap_note,
        "index_ret20": idx_ret20, "index_state": sh.get("state"),
        "closes": [round(x, 2) for x in closes[-60:]],
        "dates": [r["date"] for r in rows[-60:]],
    }


# ---------------------------------------------------------------- 交易计划
PLAN_ROW = re.compile(r"^\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")


def plans_dir() -> str:
    env = os.environ.get("MS_PLANS_DIR")
    cands = [env] if env else []
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(here, "plans"), os.path.join(os.path.dirname(here), "plans"),
              os.path.join(os.path.dirname(os.path.dirname(here)), "plans")]
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return ""


def _num(cell: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)", cell.replace(",", ""))
    return float(m.group(1)) if m else None


def _trigger(cell: str) -> tuple[float, float] | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–~到]\s*(\d+(?:\.\d+)?)", cell)
    if m:
        return float(m.group(1)), float(m.group(2))
    v = _num(cell)
    return (v, v) if v else None


def _parse_plan_file(path: str) -> list[dict]:
    """按表头解析计划表（列名含「标的/触发/仓位/止损」），找不到表头则退回启发式。"""
    lines = open(path, encoding="utf-8").read().splitlines()
    rows: list[dict] = []
    header: list[str] | None = None
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not cells:
            continue
        if any("标的" in c for c in cells) and any("止损" in c for c in cells):
            header = cells
            continue
        if set(s) <= set("|-: "):
            continue
        m = re.search(r"(\d{6})", s)
        if not m:
            continue
        code = m.group(1)
        rec = {"code": code, "file": os.path.basename(path)}
        if header and len(header) >= 3:
            def col(keyword: str) -> str | None:
                for i, h in enumerate(header):
                    if keyword in h and i < len(cells):
                        return cells[i]
                return None
            name_cell = cells[0]
            rec["name"] = re.sub(r"\d{6}", "", name_cell).strip()
            rec["kind"] = col("性质") or (cells[1] if len(cells) > 1 else "")
            rec["trigger_text"] = col("触发") or ""
            rec["trigger"] = _trigger(rec["trigger_text"])
            rec["weight"] = col("仓位") or ""
            rec["stop"] = _num(col("止损") or "")
        else:
            # 兜底：只接受「像计划行」的记录（有仓位百分比或 ≤/≥/区间 触发价）
            weight = next((c for c in cells if re.fullmatch(r"\d{1,3}%", c)), "")
            trig_cell = next((c for c in cells if re.search(r"[≤≥]|\d\s*[-–~到]\s*\d", c)), "")
            if not weight and not trig_cell:
                continue
            rec.update({"name": re.sub(r"\d{6}", "", cells[0]).strip(),
                        "kind": cells[1] if len(cells) > 1 else "",
                        "trigger_text": trig_cell,
                        "trigger": _trigger(trig_cell) if trig_cell else None,
                        "weight": weight,
                        "stop": _num(cells[-3]) if len(cells) >= 3 else None})
        rows.append(rec)
    return rows


# ---------------------------------------------------------------- 交易计划（手动添加 + md 导入）
def _load_plans() -> list[dict]:
    try:
        with open(MS_PLANS, encoding="utf-8") as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save_plans(rows: list[dict]) -> None:
    os.makedirs(DATA, exist_ok=True)
    with open(MS_PLANS, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def _plan_status(code: str, trig: tuple[float, float] | None, stop: float | None) -> dict:
    """按实时价判定一条计划的状态（触发 / 等待 / 已破止损 / 等回踩）。"""
    s = stock(code)
    item = {"name": s["name"], "close": s["close"], "state": s["state"],
            "dist_ma20": s["dist_ma20"]}
    if not trig:
        item["status"], item["tone"] = "条件单", "dim"
        return item
    lo, hi = trig
    if stop and stop >= lo:
        item["status"], item["tone"] = "止损设置无效（高于触发价）· 请重新生成", "bad"
        return item
    if stop and s["close"] < stop:
        item["status"], item["tone"] = "已破止损 · 取消", "bad"
    elif lo == hi and s["close"] >= lo:
        item["status"], item["tone"] = "触发", "good"
    elif lo != hi and lo <= s["close"] <= hi:
        item["status"], item["tone"] = "进入区间 · 可试仓", "good"
    elif s["close"] > hi:
        item["status"], item["tone"] = "高于触发价 · 等回踩", "warn"
    else:
        item["status"], item["tone"] = f"等待（差 {(lo / s['close'] - 1) * 100:+.1f}%）", "dim"
    return item


def _parse_trig(raw) -> tuple[float, float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        return (float(raw[0]), float(raw[1]))
    if raw in (None, ""):
        return None
    s = str(raw).strip()
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)", s)
    if m:
        return (float(m.group(1)), float(m.group(2)))
    v = float(re.sub(r"[^\d.]", "", s) or 0)
    return (v, v) if v else None


def update_plan(pid: int, body: dict) -> dict:
    """编辑手动计划（kind/trigger/weight/stop/note）。"""
    rows = _load_plans()
    hit = None
    for r in rows:
        if int(r.get("id") or 0) == int(pid):
            hit = r
            break
    if hit is None:
        raise DataError("这条计划不存在（可能已被删除）")
    if "kind" in body and body["kind"]:
        hit["kind"] = body["kind"]
    if "weight" in body:
        hit["weight"] = body["weight"]
    if "note" in body:
        hit["note"] = body["note"] or ""
    if "trigger" in body:
        trig = _parse_trig(body.get("trigger"))
        if trig:
            hit["trigger"] = list(trig)
            if hit.get("stop") and hit["stop"] >= trig[0]:
                hit["stop"] = round(trig[0] * 0.92, 2)
    if "stop" in body:
        hit["stop"] = float(body["stop"]) if body.get("stop") else None
    if hit.get("trigger") and hit.get("stop") and hit["stop"] >= hit["trigger"][0]:
        hit["stop"] = round(hit["trigger"][0] * 0.92, 2)
    hit["updated"] = time.strftime("%Y-%m-%d %H:%M")
    _save_plans(rows)
    return hit


def add_plan(body: dict) -> dict:
    """手动添加一条计划（也供 F1 生成计划复用）。"""
    code = str(body.get("code") or "").strip()
    if not code:
        raise DataError("缺少代码")
    sym = symbol_of(code)
    code6 = sym[2:]
    trig = _parse_trig(body.get("trigger"))
    stop = float(body["stop"]) if body.get("stop") else None
    if trig and stop and stop >= trig[0]:
        stop = round(trig[0] * 0.92, 2)   # 止损高于触发价没有意义，按 -8% 修正
    item = {
        "id": int(time.time() * 1000),
        "code": code6,
        "name": body.get("name") or _NAMES.get(sym) or code6,
        "kind": body.get("kind") or "回踩",
        "trigger": list(trig) if trig else None,
        "weight": body.get("weight") or "",
        "stop": stop,
        "note": body.get("note") or "",
        "created": time.strftime("%Y-%m-%d %H:%M"),
    }
    rows = _load_plans()
    rows = [r for r in rows if r.get("code") != code6] + [item]   # 同票覆盖
    _save_plans(rows)
    return item


def del_plan(pid: int) -> dict:
    rows = [r for r in _load_plans() if int(r.get("id") or 0) != int(pid)]
    _save_plans(rows)
    return {"ok": True, "left": len(rows)}


def del_plan_md(code6: str) -> dict:
    """从最新 plans/*.md 的表格里删掉这只票（删完没行就删文件）。"""
    d = plans_dir()
    if not d:
        raise DataError("找不到 plans/ 目录")
    files = sorted((f for f in os.listdir(d) if f.endswith(".md")), reverse=True)
    if not files:
        raise DataError("plans/ 里没有计划文件")
    path = os.path.join(d, files[0])
    kept, removed = [], 0
    for line in open(path, encoding="utf-8").read().splitlines(True):
        s = line.strip()
        if s.startswith("|") and code6 in s and ("%" in s or "元" in s):
            removed += 1
            continue
        kept.append(line)
    if not removed:
        raise DataError("这条计划不在 md 文件里（可能已被删过）")
    body = "".join(kept)
    rows_left = [l for l in kept if l.strip().startswith("|") and l.strip().startswith("| ")
                 and "标的" not in l and "---" not in l]
    if rows_left:
        open(path, "w", encoding="utf-8").write(body)
    else:
        os.remove(path)          # 表里已经没有股票，文件一起删掉
    return {"ok": True, "removed": removed, "file": files[0],
            "left": len(rows_left), "deleted_file": not rows_left}


def plan() -> dict:
    """计划 = 手动添加（data/ms_plans.json）+ plans/*.md 导入（同代码以手动为准）。"""
    out = []
    for it in _load_plans():
        item = {"code": it.get("code"), "name": it.get("name"), "kind": it.get("kind"),
                "trigger": it.get("trigger"), "weight": it.get("weight"),
                "stop": it.get("stop"), "note": it.get("note"),
                "id": it.get("id"), "source": "手动", "created": it.get("created")}
        trig = tuple(item["trigger"]) if item["trigger"] else None
        item["trigger_text"] = (f"{trig[0]:g}–{trig[1]:g}" if trig and trig[0] != trig[1]
                                else f"{trig[0]:g}" if trig else "—")
        try:
            item.update(_plan_status(item["code"], trig, item["stop"]))
        except Exception as exc:  # noqa: BLE001
            item.update({"status": "取数失败", "tone": "dim", "error": type(exc).__name__})
        out.append(item)

    md_file = None
    d = plans_dir()
    if d:
        files = sorted((f for f in os.listdir(d) if f.endswith(".md")), reverse=True)
        if files:
            md_file = files[0]
            have = {x["code"] for x in out}
            for r in _parse_plan_file(os.path.join(d, md_file)):
                if r["code"] in have:
                    continue
                item = dict(r, source="plans 文件")
                try:
                    item.update(_plan_status(r["code"], r.get("trigger"), r.get("stop")))
                except Exception:  # noqa: BLE001
                    item.update({"status": "取数失败", "tone": "dim"})
                out.append(item)

    note = "" if out else "还没有计划：点上面的「添加计划」手动加一只，或在个股页用「生成交易计划」"
    return {"ok": True, "file": md_file, "rows": out, "note": note}


# ---------------------------------------------------------------- 日内做T
# 日内做T：当日最强 T 机会的筛选参数
TOP_T_MAX = 12         # 安全上限（按时间先后截断，不是按分数截断）
TOP_T_BUCKET = 20      # 固定 20 分钟一个区间，每个区间只留最强的那个点
TOP_T_MIN_GAP = 5      # 相邻两个点至少隔 5 分钟（真实时钟），去掉同一波的连号分钟
TOP_T_MIN_CHG = 0.5    # 强度门槛：分钟涨跌 >= 0.5%
TOP_T_MIN_VMUL = 2.0   # 或者：涨跌 >= 0.25% 且量比 >= 2.0（放量小跑也算）


def _clock_minute(t: str) -> int:
    """HHMM → 当天第几分钟（真实时钟，跨午休会自然拉开距离）。"""
    try:
        return int(str(t)[:2]) * 60 + int(str(t)[2:4])
    except (TypeError, ValueError):
        return 0


def _bucket_of(t: str, is_hk: bool) -> int:
    """HHMM → 所属的固定时间桶编号。

    上午用 0、1、2…；下午统一加 1000 偏移。
    这样 11:30 与 13:01 不会因为「交易分钟都被压到午休两侧」而落进同一个桶——
    它们是上午尾盘和下午开盘，是两件事。
    """
    hm = _clock_minute(t)
    open_am = 9 * 60 + 30
    am_len = 150 if is_hk else 120          # 港股上午到 12:00，A 股到 11:30
    if hm <= open_am + am_len:
        return max(0, hm - open_am) // TOP_T_BUCKET
    return 1000 + max(0, hm - 13 * 60) // TOP_T_BUCKET


def _sid_minute(t: str, is_hk: bool) -> int:
    """把 HHMM 换算成「自开盘起的交易分钟数」，把午休挖掉。

    A 股：09:30–11:30 记 0–120，13:00–15:00 接 120–240。
    港股：09:30–12:00 记 0–150，13:00–16:00 接 150–330。
    """
    try:
        hm = int(str(t)[:2]) * 60 + int(str(t)[2:4])
    except (TypeError, ValueError):
        return 0
    open_am = 9 * 60 + 30
    if is_hk:
        am_len = 150                     # 09:30–12:00
    else:
        am_len = 120                     # 09:30–11:30
    if hm <= open_am + am_len:
        return max(0, hm - open_am)
    return am_len + max(0, hm - 13 * 60)


def pick_top_t(cand: list[dict], is_hk: bool = False) -> list[dict]:
    """从候选分钟里挑出「当日最强 T 机会」。

    之前用「按分数全局贪心 + 20 分钟内互斥」，后出现的强点会抢占窗口、
    把先前已经显示的点挤掉，导致列表和分时图上的标记会莫名消失/被覆盖。

    现在改成**固定时间分桶**：把交易日切成连续的 TOP_T_BUCKET 分钟区间，
    每个区间内只保留最强的那一个点。
    - 区间一旦过去，里面不会再冒出新分钟，结果就永久固定；
    - 后面的区间只影响自己，不可能回头覆盖前面的区间。

    分桶之后再做一次「最小间隔」过滤：按时间顺序走，与上一个保留点相隔
    不到 TOP_T_MIN_GAP 真实分钟的就丢掉**后来那个**。因为只向前丢弃，
    已经保留的点永远不会被删掉，单调性依然成立。
    这一步是为了去掉同一个波段的连号分钟（分桶边界会把一次 3 分钟的
    连续下跌切成两个桶，各出一个点，看着像重复）。
    注意间隔用真实时钟而不是交易分钟：11:28 与 13:01 交易分钟只差 3，
    但一个是上午尾盘、一个是下午开盘，属于两件事，应当都保留。

    所以「后面覆盖前面」在结构上被消除了，结果是当天数据的确定性函数，
    与什么时候打开页面无关。
    """
    buckets: dict[int, dict] = {}
    for c in cand:
        strong = abs(c["chg"]) >= TOP_T_MIN_CHG or \
            (abs(c["chg"]) >= TOP_T_MIN_CHG / 2 and c["vmul"] >= TOP_T_MIN_VMUL)
        if not strong:
            continue
        b = _bucket_of(c["t"], is_hk)
        cur = buckets.get(b)
        if cur is None or c["score"] > cur["score"]:
            buckets[b] = c

    out, last_clock = [], None
    for b in sorted(buckets):
        c = buckets[b]
        clk = _clock_minute(c["t"])
        if last_clock is not None and clk - last_clock < TOP_T_MIN_GAP:
            continue                    # 丢掉后出现的连号分钟，不回删已保留的
        out.append(c)
        last_clock = clk
        if len(out) >= TOP_T_MAX:
            break
    return out

MIN = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}"
# 同一份分时数据在 proxy 上另有一个入口，结构完全一致（data.<sym>.data.data / .qt）
MIN_PROXY = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/minute/query?code={sym}"
_MWAF_UNTIL = 0.0
_WAF_BLOCK_SECONDS = 600


def _minute_json(sym: str) -> dict:
    """取分时 JSON：主入口被反爬 WAF 拦（403/429/501）时自动切备用，并记住被拦的这段时间。"""
    global _MWAF_UNTIL
    order = [MIN, MIN_PROXY]
    if _MWAF_UNTIL > time.time():
        order.reverse()
    blocked, last = False, None
    for tmpl in order:
        try:
            req = urllib.request.Request(
                tmpl.format(sym=sym),
                headers={"User-Agent": UA, "Referer": "https://gu.qq.com/"})
            return json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429, 501):
                blocked = True
                _MWAF_UNTIL = time.time() + _WAF_BLOCK_SECONDS
            last = exc
        except Exception as exc:  # noqa: BLE001
            last = exc
    if blocked:
        raise DataError("分时数据被限流，两个通道都没取到，请稍后重试")
    raise DataError(f"分时获取失败（{type(last).__name__}），请稍后重试")


def _minute(sym: str) -> dict:
    d = _minute_json(sym)
    node = (d.get("data") or {}).get(sym) or {}
    inner = node.get("data") or {}
    rows = inner.get("data") or []
    q = (node.get("qt") or {}).get(sym) or []
    out = {"date": inner.get("date") or "", "name": q[1] if len(q) > 1 else sym,
           "prev_close": float(q[4]) if len(q) > 4 else None,
           "last": float(q[3]) if len(q) > 3 else None,
           "points": [], "unit": 100.0}
    # 腾讯分时：主板 cum_vol 单位是「手」，科创板/创业板是「股」——用首行反推
    if rows:
        f0 = rows[0].split()
        if len(f0) >= 4:
            p0, cv0, ca0 = float(f0[1]), float(f0[2]), float(f0[3])
            if cv0 > 0 and p0 > 0 and (ca0 / cv0) / p0 < 10:
                out["unit"] = 1.0
    pv = pa = 0.0
    for r in rows:
        f = r.split()
        if len(f) < 4:
            continue
        t, price, cv, ca = f[0], float(f[1]), float(f[2]), float(f[3])
        vol, amt = max(cv - pv, 0.0), max(ca - pa, 0.0)
        pv, pa = cv, ca
        shares = cv * out["unit"]
        out["points"].append({"t": t, "price": price, "vol": vol,
                              "avg": round(ca / shares, 3) if shares else price})
    return out


def _position_of(code6: str) -> dict | None:
    """从看板持仓表里找这只票（两套体系共用 data/positions.json）。"""
    try:
        with open(POSITIONS, encoding="utf-8") as f:
            rows = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    for r in rows if isinstance(rows, list) else []:
        c = str(r.get("code", "")).strip().lower()
        if c[2:] if c[:2] in ("sh", "sz", "bj") else c == code6:
            return r
    return None


def intraday(code: str) -> dict:
    sym = symbol_of(code)
    key = f"min:{sym}"

    def build():
        m = _minute(sym)
        idx = _minute("sh000001")
        pts = m["points"]
        if not pts:
            raise DataError("没有分时数据（可能未开盘）")
        prev = m["prev_close"] or pts[0]["price"]
        prices = [p["price"] for p in pts]
        high, low = max(prices), min(prices)
        amt = sum(p["vol"] * m.get("unit", 100.0) * p["price"] for p in pts)
        amp = (high - low) / prev * 100 if prev else 0

        # 大盘分时（按分钟对齐，换算成涨跌幅）
        idx_map = {}
        ip = idx["points"]
        iprev = idx["prev_close"] or (ip[0]["price"] if ip else None)
        for p in ip:
            if iprev:
                idx_map[p["t"]] = round((p["price"] / iprev - 1) * 100, 2)

        # 信号：急跌/急涨/均线穿越/偏离均价/大盘同步
        sigs = []
        vols = [p["vol"] for p in pts]
        for i, p in enumerate(pts):
            if i < 5:
                continue   # 09:30 集合竞价 + 开盘前几分钟量比失真
            base = pts[i - 1]["price"]
            chg = (p["price"] / base - 1) * 100 if base else 0
            win = vols[max(1, i - 20):i] or [1]
            vmul = p["vol"] / (sum(win) / len(win)) if sum(win) else 0
            it = idx_map.get(p["t"])
            if chg <= -0.6 and vmul >= 1.8:
                if it is not None and it <= -0.3:
                    sigs.append({"t": p["t"], "kind": "急跌正T", "tone": "good", "price": p["price"],
                                 "text": f"放量急跌 {chg:.1f}%（量 {vmul:.1f}×）+ 大盘同步 {it:+.1f}% → 正T买点候选"})
                else:
                    sigs.append({"t": p["t"], "kind": "独立杀跌", "tone": "bad", "price": p["price"],
                                 "text": f"个股独立急跌 {chg:.1f}%（大盘 {it if it is not None else 0:+.1f}%）→ 不做多T"})
            if chg >= 0.6 and vmul >= 1.8:
                sigs.append({"t": p["t"], "kind": "急涨T出", "tone": "warn", "price": p["price"],
                             "text": f"放量急涨 {chg:+.1f}%（量 {vmul:.1f}×）→ T 卖出参考"})
            if i and p["avg"]:
                a0, a1 = pts[i - 1]["avg"], p["avg"]
                dev1 = (p["price"] / a1 - 1) * 100 if a1 else 0
                if abs(dev1) >= 0.3:   # 过滤贴着均价来回抖的假信号
                    if pts[i - 1]["price"] <= a0 and p["price"] > a1:
                        sigs.append({"t": p["t"], "kind": "上穿均价", "tone": "good", "price": p["price"],
                                     "text": f"上穿分时均价（+{dev1:.1f}%）→ 转强"})
                    elif pts[i - 1]["price"] >= a0 and p["price"] < a1:
                        sigs.append({"t": p["t"], "kind": "下穿均价", "tone": "warn", "price": p["price"],
                                     "text": f"下穿分时均价（{dev1:.1f}%）→ 转弱"})
            if p["avg"]:
                dev = (p["price"] / p["avg"] - 1) * 100
                if dev >= 1.5:
                    sigs.append({"t": p["t"], "kind": "偏离均价", "tone": "warn", "price": p["price"],
                                 "text": f"高于均价 {dev:+.1f}% → T 出参考"})
                elif dev <= -1.5:
                    sigs.append({"t": p["t"], "kind": "低于均价", "tone": "good", "price": p["price"],
                                 "text": f"低于均价 {dev:.1f}% → 回补参考"})

        # 当日最强 T 机会（按 |涨跌| × 量能倍数 排序，间隔 20 分钟去重）
        cand = []
        for i, p in enumerate(pts):
            if i < 5:
                continue   # 09:30 集合竞价 + 开盘前几分钟量比失真
            base = pts[i - 1]["price"]
            chg = (p["price"] / base - 1) * 100 if base else 0
            win = vols[max(1, i - 20):i] or [1]
            vmul = p["vol"] / (sum(win) / len(win)) if sum(win) else 0
            if vmul <= 0:
                continue
            cand.append({"t": p["t"], "price": p["price"], "chg": round(chg, 2),
                         "vmul": round(vmul, 1), "index_pct": idx_map.get(p["t"]),
                         "score": abs(chg) * min(vmul, 6), "dir": "up" if chg > 0 else "down"})
        cand.sort(key=lambda x: x["score"], reverse=True)
        top = pick_top_t(cand, is_hk(sym))

        # 去重：同类信号 10 分钟内只留第一个
        dedup, last = [], {}
        for s in sigs:
            gap = 20 if "均价" in s["kind"] else 10
            if s["kind"] in last and int(s["t"]) - last[s["kind"]] < gap:
                continue
            last[s["kind"]] = int(s["t"])
            dedup.append(s)

        # 适合度（11-intraday.md：波动 + 成交 + 趋势）
        try:
            st = stock(code)
            state, d20 = st["state"], st["dist_ma20"]
        except Exception:  # noqa: BLE001
            state, d20, st = "—", None, {}
        amount_yi = round(amt / 1e8, 2)
        tags = []
        if amp >= 2:
            tags.append(f"振幅 {amp:.1f}% 够做T")
        else:
            tags.append(f"振幅仅 {amp:.1f}%，做T空间不足")
        if amount_yi >= 3:
            tags.append(f"成交 {amount_yi} 亿，量能充足")
        else:
            tags.append(f"成交 {amount_yi} 亿，量能偏弱")
        if state == "多头排列":
            tags.append("日线多头，适合正T")
        elif state == "空头排列":
            tags.append("日线空头，不做多T")
        else:
            tags.append(f"日线{state}，只做小仓T")
        score = (1 if amp >= 2 else 0) + (1 if amount_yi >= 3 else 0) + (1 if state == "多头排列" else 0)

        # 早盘双杀（做T式加仓前置）
        morning = [p for p in pts if "0930" <= p["t"] <= "1000"]
        m_low = min((p["price"] for p in morning), default=None)
        early = None
        if m_low and prev:
            early_chg = (m_low / prev - 1) * 100
            i_low = min((v for k, v in idx_map.items() if "0930" <= k <= "1000"), default=None)
            early = {"stock_pct": round(early_chg, 2), "index_pct": i_low,
                     "ok": bool(early_chg <= -0.5 and (i_low is not None and i_low <= -0.5))}

        pos = _position_of(sym[2:])
        position = None
        if pos:
            try:
                cost = float(pos.get("cost") or 0)
                shares = float(pos.get("shares") or 0) if pos.get("shares") else 0
                stop = float(pos.get("entry_stop") or cost * 0.88)
                position = {
                    "cost": round(cost, 3), "shares": int(shares), "weight": pos.get("weight"),
                    "entry_stop": round(stop, 2), "opened_at": pos.get("opened_at"),
                    "entry_model": pos.get("entry_model"),
                    "pl_pct": round((pts[-1]["price"] / cost - 1) * 100, 2) if cost else None,
                    "dist_stop": round((stop / pts[-1]["price"] - 1) * 100, 2) if stop else None,
                }
            except (TypeError, ValueError):
                position = None

        # 支撑 / 压力位：做T要贴着位阶做，脱离位阶的急涨急杀不做
        # 口径：分时均价（最贴身）+ MA5/MA10/MA20（10-ma-trend）+ 今日低 + 昨收
        now_price = pts[-1]["price"]

        def _lv(label, price, kind="ma"):
            try:
                p = float(price)
            except (TypeError, ValueError):
                return None
            if p <= 0:
                return None
            return {"name": label, "price": round(p, 2), "kind": kind,
                    "dist": round((p / now_price - 1) * 100, 2) if now_price else None}

        raw_levels = [
            _lv("分时均价", pts[-1].get("avg"), "avg"),
            _lv("MA5", st.get("ma5")),
            _lv("MA10", st.get("ma10")),
            _lv("MA20", st.get("ma20")),
            _lv("今日最低", low, "intraday"),
            _lv("昨收", prev, "prev"),
        ]
        levels, seen = [], []
        for lv in sorted([x for x in raw_levels if x], key=lambda z: -z["price"]):
            if any(abs(lv["price"] - s) / s < 0.003 for s in seen):
                continue          # 价格太接近的位阶合并，避免一堵墙上标 4 条线
            seen.append(lv["price"])
            levels.append(lv)
        for lv in levels:
            lv["side"] = "support" if lv["price"] <= now_price else "resist"

        return {
            "code": sym[2:], "name": m["name"], "date": m["date"], "prev_close": prev,
            "position": position,
            "levels": levels,
            "last": pts[-1]["price"], "chg": round((pts[-1]["price"] / prev - 1) * 100, 2) if prev else 0,
            "high": high, "low": low, "amp": round(amp, 2), "amount_yi": amount_yi,
            "state": state, "dist_ma20": d20, "score": score, "tags": tags,
            "early": early,
            "topT": top,
            "topT_rule": {"max": TOP_T_MAX, "bucket_min": TOP_T_BUCKET,
                          "min_gap": TOP_T_MIN_GAP,
                          "min_chg": TOP_T_MIN_CHG, "min_vmul": TOP_T_MIN_VMUL},
            "range_pos": round((pts[-1]["price"] - low) / (high - low) * 100, 0) if high > low else 50,
            "points": pts[:600], "index": [{"t": k, "pct": v} for k, v in list(idx_map.items())[:600]],
            "signals": dedup[-40:],
        }
    return _cached(key, build, ttl=60)


# ---------------------------------------------------------------- 复盘（A1/A2）
REVIEWS = os.path.join(DATA, "reviews.json")
TAGS = ["时机-追高", "时机-逆势", "位置-接刀", "纪律-不止损",
        "纪律-亏损加仓", "仓位-超限", "仓位-大赚变小赚", "方向-跟风当龙头"]
LAYERS = ["时机", "方向", "位置", "执行"]


def reviews() -> dict:
    try:
        with open(REVIEWS, encoding="utf-8") as f:
            rows = json.load(f)
        rows = rows if isinstance(rows, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        rows = []
    rows = sorted(rows, key=lambda r: (r.get("date") or "", r.get("id") or 0), reverse=True)
    closed = [r for r in rows if r.get("pl_pct") not in (None, "")]
    win = sum(1 for r in closed if float(r["pl_pct"]) > 0)
    by_tag: dict[str, int] = {}
    by_layer = {L: {"对": 0, "错": 0} for L in LAYERS}
    by_month: dict[str, dict] = {}
    for r in rows:
        for t in r.get("tags") or []:
            by_tag[t] = by_tag.get(t, 0) + 1
        for L in LAYERS:
            v = (r.get("layers") or {}).get(L)
            if v in ("对", "错"):
                by_layer[L][v] += 1
        m = (r.get("date") or "")[:7]
        if m:
            b = by_month.setdefault(m, {"n": 0, "win": 0, "sum": 0.0})
            b["n"] += 1
            if r.get("pl_pct") not in (None, ""):
                b["sum"] += float(r["pl_pct"])
                if float(r["pl_pct"]) > 0:
                    b["win"] += 1
    stats = {
        "total": len(rows), "closed": len(closed),
        "win_rate": round(win / len(closed) * 100, 1) if closed else None,
        "avg_pl": round(sum(float(r["pl_pct"]) for r in closed) / len(closed), 2) if closed else None,
        "by_tag": sorted(({"tag": k, "n": v} for k, v in by_tag.items()), key=lambda x: -x["n"]),
        "by_layer": by_layer,
        "by_month": [{"month": k, **v, "avg": round(v["sum"] / v["n"], 2) if v["n"] else 0}
                     for k, v in sorted(by_month.items(), reverse=True)][:6],
        "tags": TAGS, "layers": LAYERS,
    }
    return {"rows": rows, "stats": stats}


def add_review(body: dict) -> dict:
    rows = reviews()["rows"]
    body = dict(body)
    body["id"] = int(time.time() * 1000)
    body["created"] = time.strftime("%Y-%m-%d %H:%M")
    rows.append(body)
    os.makedirs(DATA, exist_ok=True)
    with open(REVIEWS, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    return {"ok": True, "id": body["id"]}


def del_review(rid: int) -> dict:
    rows = [r for r in reviews()["rows"] if int(r.get("id") or 0) != int(rid)]
    with open(REVIEWS, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    return {"ok": True, "left": len(rows)}


# ---------------------------------------------------------------- 市场情绪（E3）
UT = "7eea3edcaed734bea9cbfc24409ed989"
POOLSIZE = 600        # 一天可能 400+ 家涨停，pagesize=100 会把最高连板截断
HIST_DAYS = 20        # 用近 N 个交易日作为情绪的对照基准
HIST_LOOKBACK_DAYS = 45   # 回看窗口上限（东财涨停池只留约 3 周历史，再往前是空）
HIST_FILE = os.path.join(DATA, "ms_sentiment_hist.json")


def _pool(kind: str, date: str | None = None, pz: int = POOLSIZE) -> dict:
    """涨停/跌停池。tc=家数（全量准确），lbc=连板数。

    按连板数降序取，保证最高连板不会被分页截断（按封板时间升序时，
    第 100 条之后可能出现更高的板）。
    """
    d0 = date or time.strftime("%Y%m%d")
    url = (f"https://push2ex.eastmoney.com/getTopic{kind}Pool?ut={UT}&dpt=wz.ztzt"
           f"&Pageindex=0&pagesize={pz}&sort=lbc%3Adesc&date={d0}")
    try:
        d = _get(url, "https://quote.eastmoney.com/", tries=1)
    except DataError:
        return {"tc": None, "max_board": None, "top": [], "ok": False}
    data = d.get("data") or {}
    items = data.get("pool") or []
    boards = [i.get("lbc") or 0 for i in items]
    top = [{"name": i.get("n"), "board": i.get("lbc"), "industry": i.get("hybk")}
           for i in sorted(items, key=lambda x: -(x.get("lbc") or 0))[:5]]
    tc = data.get("tc")
    return {"tc": tc, "max_board": max(boards) if boards else 0,
            "top": top, "ok": tc is not None}


def _pct_rank(value, series) -> int | None:
    """value 在 series 中的百分位（0—100）。series 为空返回 None。"""
    if not series:
        return None
    below = sum(1 for x in series if x < value)
    return round(below / len(series) * 100)


def _hist_dates(n: int) -> list[str]:
    """从今天往前取若干工作日的日期串。

    东财涨停池只保留约 3 周历史（再往前查会返回空），所以回看窗口按自然日
    封顶，避免为了凑满 n 天而空打几十个无效请求。
    """
    out, day = [], datetime.date.today()
    floor = day - datetime.timedelta(days=HIST_LOOKBACK_DAYS)
    while day >= floor and len(out) < n * 2:
        if day.weekday() < 5:
            out.append(day.strftime("%Y%m%d"))
        day -= datetime.timedelta(days=1)
    return out


def _build_hist() -> dict:
    """抓近 N 个交易日的涨停/跌停家数与最高连板，落盘缓存，一天只算一次。"""
    import concurrent.futures as cf
    need = HIST_DAYS + 2
    dates = _hist_dates(need)
    rows = []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        fut = {dt: (ex.submit(_pool, "ZT", dt), ex.submit(_pool, "DT", dt)) for dt in dates}
        for dt, (fz, fd) in fut.items():
            zt, dtp = fz.result(), fd.result()
            if not zt["ok"] or not zt["tc"]:
                continue                                # 周末 / 节假日 / 取数失败
            rows.append({"date": dt, "lu": zt["tc"], "ld": dtp["tc"] or 0,
                         "mb": zt["max_board"] or 0})
    rows.sort(key=lambda r: r["date"])
    hist = {"built": time.strftime("%Y-%m-%d %H:%M:%S"), "symbol": "上证",
            "days": rows[-HIST_DAYS:]}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(HIST_FILE, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False)
    except OSError:
        pass
    return hist


def _hist() -> list[dict]:
    """近 N 个交易日的样本；当天构建过就直接用文件，否则重抓。"""
    try:
        with open(HIST_FILE, encoding="utf-8") as f:
            hist = json.load(f)
        days = hist.get("days") or []
        if str(hist.get("built", ""))[:10] == time.strftime("%Y-%m-%d") and len(days) >= 5:
            return days
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return _build_hist().get("days") or []


def sentiment() -> dict:
    def build():
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            fz, fd = ex.submit(_pool, "ZT"), ex.submit(_pool, "DT")
            zt, dt = fz.result(), fd.result()
        ov = overview()
        sh = ov["indices"].get("上证") or {}
        chg = sh.get("ret1")

        # 取数失败绝不当 0：涨停池挂掉时 (lu-ld) 会从 +73 变成 -15，
        # 市场明明过热却被读成偏冷，比不给数字危险得多。
        missing = [n for n, ok in (("涨停池", zt["ok"]), ("跌停池", dt["ok"])) if not ok]
        if missing:
            return {"limit_up": zt["tc"], "limit_down": dt["tc"], "max_board": zt["max_board"],
                    "zt_top": zt["top"], "dt_top": dt["top"],
                    "index_chg": chg, "index_state": sh.get("state"),
                    "temp": None, "level": "取数失败", "missing": missing,
                    "asof": time.strftime("%m-%d %H:%M"),
                    "note": f"{'、'.join(missing)}取数失败，温度不计算——"
                            "不要把它当成冰点，此时该看指数和量能自己做判断"}

        lu, ld, mb = zt["tc"], dt["tc"] or 0, zt["max_board"] or 0
        today = time.strftime("%Y%m%d")
        # 基准样本要排除当天：否则拿今天和「含今天」的分布比，分位会被自己稀释
        hist = [r for r in _hist() if r["date"] < today]
        net_hist = [r["lu"] - r["ld"] for r in hist] if hist else []
        mb_hist = [r["mb"] for r in hist] if hist else []
        net_pct = _pct_rank(lu - ld, net_hist)
        mb_pct = _pct_rank(mb, mb_hist)

        if net_pct is None:
            # 没有历史样本时退回旧口径，但把降级原因写出来
            temp = 50 + (chg or 0) * 8 + (lu - ld) * 0.6 + (mb - 3) * 3
            basis = "无历史样本，按绝对口径估算（对比基准缺失，仅作参考）"
        else:
            # 以近 N 个交易日的分布为基准：分位 50 = 典型日，
            # 这样"普通日"落在中性，而不是像绝对口径那样一上来就偏热。
            idx_term = max(-15.0, min(15.0, (chg or 0) * 8))
            temp = 50 + idx_term + (net_pct - 50) * 0.7 + ((mb_pct or 50) - 50) * 0.2
            basis = (f"以近 {len(hist)} 个交易日为基准：涨跌停净额处于 "
                     f"{net_pct}% 分位，最高连板处于 {mb_pct}% 分位")
        temp = max(0, min(100, round(temp)))
        level = "过热" if temp >= 80 else "偏热" if temp >= 60 else "中性" if temp >= 40 else "偏冷" if temp >= 25 else "冰点"
        return {"limit_up": lu, "limit_down": ld, "max_board": mb,
                "zt_top": zt["top"], "dt_top": dt["top"],
                "index_chg": chg, "index_state": sh.get("state"),
                "temp": temp, "level": level, "missing": [],
                "net_pct": net_pct, "mb_pct": mb_pct, "hist_days": len(hist),
                "asof": time.strftime("%m-%d %H:%M"),
                "note": basis + "。注意涨停家数是当日累计值，盘中读数天然偏低，"
                                "跨时段不可直接比较"}
    return _cached("sentiment", build, ttl=300)


# ---------------------------------------------------------------- 逃顶信号（E2）
def top_signal(name: str = "上证") -> dict:
    sym = INDEX.get(name)
    if not sym:
        raise DataError(f"未知指数: {name}")
    rows = None
    for attempt in range(3):
        try:
            rows = kline(sym, 130, tries=2, timeout=12)
            break
        except DataError:
            if attempt == 2:
                raise
            time.sleep(1.2)
    s = summarize(rows)
    vols = [r["vol"] for r in rows]
    v5 = sum(vols[-5:]) / 5
    v20 = sum(vols[-20:]) / 20
    sig = []
    if s["close"] >= s["high20"] * 0.995 and v5 < v20 * 0.9:
        sig.append({"kind": "量价背离", "tone": "warn",
                    "text": f"指数接近 20 日高点，但 5 日均量只有 20 日的 {v5 / v20 * 100:.0f}% → 量能收敛"})
    if s["dist_ma20"] and s["dist_ma20"] > 5 and (s["ret5"] or 0) > 5:
        sig.append({"kind": "短期过热", "tone": "warn",
                    "text": f"距 MA20 +{s['dist_ma20']}%，5 日 +{s['ret5']}% → 上涨势能消耗过快"})
    if s["close"] < (s["ma20"] or 0):
        sig.append({"kind": "均线破位", "tone": "bad",
                    "text": f"已跌破 MA20（{s['ma20']}），按 10-ma-trend 应减仓防守"})
    if (s["ret5"] or 0) < -3:
        sig.append({"kind": "短期走弱", "tone": "bad", "text": f"5 日 {s['ret5']}%，短期趋势转弱"})
    if not sig:
        sig.append({"kind": "无顶部信号", "tone": "good", "text": "未见量价背离/过热/破位，按趋势持有"})
    verdict = "减仓" if any(x["tone"] == "bad" for x in sig) else \
              "警惕" if any(x["tone"] == "warn" for x in sig) else "持有"
    return {"index": name, "date": s["date"], "close": s["close"], "state": s["state"],
            "ret5": s["ret5"], "ret20": s["ret20"], "dist_ma20": s["dist_ma20"],
            "vol5_vs_20": round(v5 / v20 * 100, 0) if v20 else None,
            "signals": sig, "verdict": verdict}


# ---------------------------------------------------------------- 抄底扫描（E1）
def bottom_scan(limit: int = 60) -> dict:
    import concurrent.futures as cf

    def build():
        source = "成交额榜"
        try:
            items = _em_list("m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23", "f12,f14,f3,f6",
                             pz=max(20, min(limit, 100)), fid="f6")
        except DataError:
            items = []
        if not items:
            source = "内置活跃池（东财列表不可用，降级）"
            items = [{"f12": c, "f14": _NAMES.get(symbol_of(c), c), "f3": None}
                     for c in FALLBACK_UNIVERSE[:max(10, limit)]]
        cands = []
        def one(it):
            code = str(it.get("f12") or "")
            if not code:
                return None
            try:
                s = summarize(kline(symbol_of(code), 70, tries=1, timeout=8))
            except Exception:  # noqa: BLE001
                return None
            if s["no_new_low"] >= 3 and s["state"] in ("多头排列", "均线粘合") and (s["ret20"] or 0) < 0:
                return {"code": code, "name": _NAMES.get(symbol_of(code)) or it.get("f14"), "state": s["state"],
                        "no_new_low": s["no_new_low"], "ret5": s["ret5"], "ret20": s["ret20"],
                        "dist_ma20": s["dist_ma20"], "close": s["close"], "chg": it.get("f3")}
            return None
        with cf.ThreadPoolExecutor(max_workers=10) as ex:
            for r in ex.map(one, items):
                if r:
                    cands.append(r)
        cands.sort(key=lambda r: (-(r["no_new_low"] or 0), r["ret20"] or 0))
        return {"rows": cands, "scanned": len(items), "source": source,
                "asof": time.strftime("%m-%d %H:%M"), "limit": limit}
    return _cached(f"bottom:{limit}", build, ttl=600)


# ---------------------------------------------------------------- 超预期（D3）
def superexpect(code: str, date: str) -> dict:
    sym = symbol_of(code)
    rows = kline(sym, 130)
    target = date.replace("-", "")
    idx = next((i for i, r in enumerate(rows) if r["date"].replace("-", "") >= target), None)
    if idx is None or idx == 0:
        raise DataError("消息日期超出 K 线范围")
    base = rows[idx - 1]["close"]
    d0 = rows[idx]
    after = rows[idx + 1: idx + 4]
    def pct(v):
        return round((v / d0["close"] - 1) * 100, 2) if v else None
    d1 = pct(after[0]["close"]) if len(after) > 0 else None
    d3 = pct(after[2]["close"]) if len(after) > 2 else None
    now = round((rows[-1]["close"] / d0["close"] - 1) * 100, 2)
    day0 = round((d0["close"] / base - 1) * 100, 2)
    s = summarize(rows)
    if d3 is not None and d3 > 2 and rows[-1]["close"] > d0["high"]:
        verdict, tone = "超预期（消息冷却后仍走强且创新高）", "good"
    elif d3 is not None and d3 < -2:
        verdict, tone = "低于预期（一日游）", "bad"
    else:
        verdict, tone = "一般（没有明显超预期）", "dim"
    return {"code": sym[2:], "name": _NAMES.get(sym, sym), "date": d0["date"],
            "msg_pct": day0, "d1": d1, "d3": d3, "now": now,
            "state": s["state"], "dist_ma20": s["dist_ma20"],
            "verdict": verdict, "tone": tone}


# ---------------------------------------------------------------- 计划生成（F1）
def make_plan(code: str, account: float = 1_000_000, weight: float = 15,
              trigger: float | None = None, stop: float | None = None,
              kind: str = "回踩", note: str = "") -> dict:
    """按体系生成一份 md 计划（F1），并落到 plans/ 目录。"""
    s = stock(code)
    trigger = float(trigger or s["close"])
    stop = float(stop or s["stop"])
    fixed = ""
    if stop >= trigger:      # 止损不能高于触发价（常见于已跌破 MA20 的票）
        stop = round(min(trigger * 0.92, s["stop_line"] or trigger * 0.92), 2)
        fixed = "（原止损高于触发价，已按 -8% 修正）"
        note = (note + " " + fixed).strip()
    shares = int(account * weight / 100 / trigger / 100) * 100
    loss = round((trigger - stop) * shares, 0)
    dd = plans_dir()
    if not dd:
        raise DataError("找不到 plans/ 目录")
    day = time.strftime("%Y-%m-%d")
    name = f"{day}-{s['code']}-计划.md"
    path = os.path.join(dd, name)
    lines = [
        f"# 交易计划 · {day} · {s['name']}（{s['code']}）", "",
        "> 由看板按梅森体系自动生成，口径见 `references/07-buy-points.md`、`04-stop-loss.md`。", "",
        "## 一、位置判断", "",
        f"- 均线三态：{s['state']}；距 MA20：{s['dist_ma20']}%；20 日区间：{s['low20']}–{s['high20']}",
        f"- 买点判定：{s['zone']}",
        f"- 命中信号：{'、'.join(s['signals']) if s['signals'] else '无（当前不满足体系买点）'}", "",
        "## 二、交易计划", "",
        "| 标的 | 性质 | 触发价 | 仓位 | 金额 | 止损位 | 最大亏损 | 占账户 |",
        "|---|---|---|---|---|---|---|---|",
        f"| {s['name']} {s['code']} | {kind} | {trigger:.2f} | {weight:.0f}% | "
        f"{account * weight / 100 / 1e4:.1f} 万 | {stop:.2f} | {loss:.0f} 元 | "
        f"-{(trigger - stop) * shares / account * 100:.2f}% |", "",
        "## 三、执行要点", "",
        f"- 股数 {shares}，占用 {shares * trigger / 1e4:.2f} 万；结构位止损 {s['stop_struct']}，-15% 定线 {s['stop_line']}",
        f"- 建议仓位：{s['cap']}（{s['cap_note']}）",
        "- 盈利后再加仓；跌破止损无条件离场；当日 T 成可转加仓、T 错必平（11-intraday.md）",
    ]
    if note:
        lines += ["", "## 四、备注", "", note]
    md = "\n".join(lines) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    return {"ok": True, "file": name, "path": path, "markdown": md,
            "row": {"code": s["code"], "name": s["name"], "trigger": trigger, "stop": stop,
                    "shares": shares, "loss": loss, "weight": weight}}
