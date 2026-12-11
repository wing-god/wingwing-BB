"""Deterministic risk calculation and evaluation engine (no AI)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

HKT = timezone(timedelta(hours=8))

DEFAULT_THRESHOLDS: dict[str, float | int] = {
    "daily_drop_pct": -3.0,
    "five_day_drop_pct": -5.0,
    "volume_spike_ratio": 2.0,
    "upcoming_dividend_days": 7,
    "upcoming_earnings_days": 7,
    "northbound_1d_drop_pp": -0.3,
    "northbound_window_drop_pp": -0.5,
}


def merge_thresholds(user_thresholds: dict[str, Any] | None) -> dict[str, float | int]:
    """Merge user-configured thresholds over defaults with numeric validation."""
    merged = dict(DEFAULT_THRESHOLDS)
    if not user_thresholds:
        return merged
    for key, default_val in DEFAULT_THRESHOLDS.items():
        if key in user_thresholds and user_thresholds[key] is not None:
            val = user_thresholds[key]
            merged[key] = int(val) if isinstance(default_val, int) else float(val)
    return merged


def ms_to_hkt_str(ms: int | float | None) -> str | None:
    if ms is None:
        return None
    dt = datetime.fromtimestamp(float(ms) / 1000.0, tz=HKT)
    return dt.strftime("%Y-%m-%d %H:%M:%S HKT")


def sec_to_hkt_str(sec: int | float | None) -> str | None:
    if sec is None:
        return None
    dt = datetime.fromtimestamp(float(sec), tz=HKT)
    return dt.strftime("%Y-%m-%d %H:%M:%S HKT")


def sec_to_hkt_date(sec: int | float | None) -> str | None:
    if sec is None:
        return None
    dt = datetime.fromtimestamp(float(sec), tz=HKT)
    return dt.strftime("%Y-%m-%d")


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or val == "--":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None or val == "" or val == "--":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _parse_iso_date(text: Any) -> date | None:
    if not text or not isinstance(text, str):
        return None
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def process_quote(raw_quote: dict[str, Any] | None, error_reason: str | None = None) -> dict[str, Any]:
    """Extract required quote fields and compute daily change percentage."""
    if error_reason:
        return {"status": "missing", "reason": f"資料缺失：{error_reason}"}
    if not raw_quote:
        return {"status": "missing", "reason": "資料缺失：無報價資料"}

    required_fields = (
        "last_price",
        "prev_close_price",
        "high_price",
        "low_price",
        "amplitude",
        "volume",
        "turnover_rate",
        "suspension",
        "sec_status",
        "data_time",
    )
    missing_fields = [f for f in required_fields if raw_quote.get(f) is None]

    last_price = _to_float(raw_quote.get("last_price"))
    prev_close = _to_float(raw_quote.get("prev_close_price"))
    daily_change_pct: float | None = None
    if last_price is not None and prev_close is not None and prev_close > 0:
        daily_change_pct = round((last_price / prev_close - 1.0) * 100.0, 2)
    else:
        if "daily_change_pct" not in missing_fields:
            missing_fields.append("daily_change_pct(prev_close_price<=0或缺失)")

    data_time = _to_int(raw_quote.get("data_time"))
    name = raw_quote.get("tc_name") or raw_quote.get("name") or raw_quote.get("sc_name")

    result: dict[str, Any] = {
        "status": "missing" if missing_fields else "ok",
        "reason": f"資料缺失：缺少欄位 {', '.join(missing_fields)}" if missing_fields else None,
        "name": name,
        "last_price": last_price,
        "prev_close_price": prev_close,
        "daily_change_pct": daily_change_pct,
        "high_price": _to_float(raw_quote.get("high_price")),
        "low_price": _to_float(raw_quote.get("low_price")),
        "amplitude": _to_float(raw_quote.get("amplitude")),
        "volume": _to_int(raw_quote.get("volume")),
        "turnover_rate": _to_float(raw_quote.get("turnover_rate")),
        "suspension": raw_quote.get("suspension"),
        "sec_status": raw_quote.get("sec_status"),
        "data_time": data_time,
        "data_time_hkt": ms_to_hkt_str(data_time),
    }
    return result


def process_kline(
    raw_bars: list[dict[str, Any]] | None,
    error_reason: str | None = None,
) -> dict[str, Any]:
    """Compute 5-day price change (%) and today's volume relative to prior 20-day avg."""
    if error_reason:
        return {"status": "missing", "reason": f"資料缺失：{error_reason}"}
    if not raw_bars:
        return {"status": "missing", "reason": "資料缺失：無 K 線資料"}

    bars = sorted(
        raw_bars,
        key=lambda b: (int(b.get("date") or 0), int(b.get("time_key") or 0)),
    )

    reasons: list[str] = []
    five_day_change_pct: float | None = None
    if len(bars) >= 6:
        latest_close = _to_float(bars[-1].get("close_price"))
        base_close = _to_float(bars[-6].get("close_price"))
        if latest_close is not None and base_close is not None and base_close > 0:
            five_day_change_pct = round((latest_close / base_close - 1.0) * 100.0, 2)
        else:
            reasons.append("近5日收盤價欄位缺失")
    else:
        reasons.append(f"K線僅 {len(bars)} 日，不足 6 日計算近5日升跌幅")

    volume_ratio_20d: float | None = None
    avg_20d_volume: float | None = None
    latest_volume = _to_int(bars[-1].get("volume")) if bars else None
    if len(bars) >= 21:
        prior_20 = [_to_int(b.get("volume")) for b in bars[-21:-1]]
        if any(v is None for v in prior_20) or latest_volume is None:
            reasons.append("成交量欄位缺失")
        else:
            total_20 = sum(v for v in prior_20 if v is not None)
            if total_20 > 0:
                avg_20d_volume = round(total_20 / 20.0, 2)
                volume_ratio_20d = round(latest_volume / avg_20d_volume, 2)
            else:
                reasons.append("前20日平均成交量為 0")
    else:
        reasons.append(f"K線僅 {len(bars)} 日，不足 21 日計算20日均量比")

    name = bars[-1].get("tc_name") or bars[-1].get("name") or bars[-1].get("sc_name")
    return {
        "status": "missing" if reasons else "ok",
        "reason": f"資料缺失：{'；'.join(reasons)}" if reasons else None,
        "name": name,
        "bar_count": len(bars),
        "latest_date": str(bars[-1].get("date")) if bars[-1].get("date") is not None else None,
        "five_day_change_pct": five_day_change_pct,
        "today_kline_volume": latest_volume,
        "avg_20d_volume": avg_20d_volume,
        "volume_ratio_20d": volume_ratio_20d,
    }


def process_stock_connect(
    raw_items: list[dict[str, Any]] | None,
    error_reason: str | None = None,
) -> dict[str, Any]:
    """Process Stock Connect holding ratio records (convert Unix seconds to HKT)."""
    if error_reason:
        return {"status": "missing", "reason": f"資料缺失：{error_reason}", "records": []}
    if not raw_items:
        return {
            "status": "missing",
            "reason": "資料缺失：無港股通北水紀錄（可能非港股通標的）",
            "records": [],
        }

    sorted_items = sorted(
        raw_items,
        key=lambda item: _to_int(item.get("timestamp")) or 0,
        reverse=True,
    )

    records: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    for idx, item in enumerate(sorted_items):
        ts = _to_int(item.get("timestamp"))
        hold_ratio = _to_float(item.get("hold_ratio"))
        net_buy_vol = _to_int(item.get("net_buy_shares"))
        net_buy_amount = _to_float(item.get("net_buy_amount"))

        if idx == 0:
            if ts is None:
                missing_fields.append("timestamp")
            if hold_ratio is None:
                missing_fields.append("hold_ratio")
            if net_buy_vol is None:
                missing_fields.append("net_buy_vol")
            if net_buy_amount is None:
                missing_fields.append("net_buy_amount")

        # Note: deliberately omit hold_cost / hold_shares; use net_buy_vol key
        records.append(
            {
                "timestamp": ts,
                "date_hkt": sec_to_hkt_date(ts),
                "time_hkt": sec_to_hkt_str(ts),
                "hold_ratio": hold_ratio,
                "net_buy_vol": net_buy_vol,
                "net_buy_amount": net_buy_amount,
            }
        )

    hold_ratio_1d_diff: float | None = None
    hold_ratio_window_diff: float | None = None
    if len(records) >= 2:
        latest_r = records[0].get("hold_ratio")
        prev_r = records[1].get("hold_ratio")
        earliest_r = records[-1].get("hold_ratio")
        if latest_r is not None and prev_r is not None:
            hold_ratio_1d_diff = round(latest_r - prev_r, 3)
        if latest_r is not None and earliest_r is not None:
            hold_ratio_window_diff = round(latest_r - earliest_r, 3)

    return {
        "status": "missing" if missing_fields else "ok",
        "reason": f"資料缺失：缺少欄位 {', '.join(missing_fields)}" if missing_fields else None,
        "latest": records[0] if records else None,
        "hold_ratio_1d_diff": hold_ratio_1d_diff,
        "hold_ratio_window_diff": hold_ratio_window_diff,
        "records": records,
    }


def process_news(
    raw_items: list[dict[str, Any]] | None,
    error_reason: str | None = None,
) -> dict[str, Any]:
    """Retain ONLY title, publish_time (ms), source, url; discard content."""
    if error_reason:
        return {"status": "missing", "reason": f"資料缺失：{error_reason}", "items": []}
    if raw_items is None:
        return {"status": "missing", "reason": "資料缺失：無新聞回應", "items": []}

    cleaned: list[dict[str, Any]] = []
    for item in raw_items:
        pub_ms = _to_int(item.get("publish_time"))
        title = item.get("title")
        source = item.get("source")
        url = item.get("url")
        if not title and not url:
            continue
        cleaned.append(
            {
                "title": title or "（無標題）",
                "publish_time": pub_ms,
                "publish_time_hkt": ms_to_hkt_str(pub_ms),
                "source": source or "未知來源",
                "url": url or "",
            }
        )

    return {"status": "ok", "reason": None, "items": cleaned}


def evaluate_risk_signals(
    quote: dict[str, Any],
    kline: dict[str, Any],
    northbound: dict[str, Any],
    news: dict[str, Any],
    dividends: list[dict[str, Any]],
    earnings: list[dict[str, Any]],
    dividend_errors: list[str],
    earnings_errors: list[str],
    thresholds: dict[str, float | int],
    ref_date: date,
) -> tuple[str, list[dict[str, str]]]:
    """Evaluate deterministic rule-based risk signals for one stock."""
    signals: list[dict[str, str]] = []

    if quote.get("status") == "ok":
        if quote.get("suspension") is True or (
            quote.get("sec_status")
            and str(quote.get("sec_status")).upper() != "NORMAL"
        ):
            signals.append(
                {
                    "code": "SUSPENDED",
                    "level": "high",
                    "label": "停牌／交易異常",
                    "detail": f"suspension={quote.get('suspension')}, sec_status={quote.get('sec_status')}",
                }
            )

        daily_chg = quote.get("daily_change_pct")
        if daily_chg is not None and daily_chg <= float(thresholds["daily_drop_pct"]):
            signals.append(
                {
                    "code": "DAILY_DROP",
                    "level": "high",
                    "label": "單日大跌",
                    "detail": f"當日 {daily_chg:+.2f}%（閾值 <= {thresholds['daily_drop_pct']}%）",
                }
            )
    else:
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "high",
                "label": "報價資料缺失",
                "detail": quote.get("reason") or "資料缺失",
            }
        )

    if kline.get("status") == "ok":
        five_chg = kline.get("five_day_change_pct")
        if five_chg is not None and five_chg <= float(thresholds["five_day_drop_pct"]):
            signals.append(
                {
                    "code": "FIVE_DAY_DROP",
                    "level": "high",
                    "label": "近5日大跌",
                    "detail": f"近5日 {five_chg:+.2f}%（閾值 <= {thresholds['five_day_drop_pct']}%）",
                }
            )
        vol_ratio = kline.get("volume_ratio_20d")
        if vol_ratio is not None and vol_ratio >= float(thresholds["volume_spike_ratio"]):
            signals.append(
                {
                    "code": "VOLUME_SPIKE",
                    "level": "medium",
                    "label": "成交量放大",
                    "detail": f"今日為20日均量 {vol_ratio:.2f} 倍（閾值 >= {thresholds['volume_spike_ratio']}x）",
                }
            )
    else:
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "medium",
                "label": "K線資料缺失",
                "detail": kline.get("reason") or "資料缺失",
            }
        )

    if northbound.get("status") == "ok":
        diff_1d = northbound.get("hold_ratio_1d_diff")
        diff_win = northbound.get("hold_ratio_window_diff")
        triggered_1d = diff_1d is not None and diff_1d <= float(
            thresholds["northbound_1d_drop_pp"]
        )
        triggered_win = diff_win is not None and diff_win <= float(
            thresholds["northbound_window_drop_pp"]
        )
        if triggered_1d:
            signals.append(
                {
                    "code": "NORTHBOUND_DROP",
                    "level": "medium",
                    "label": "北水單日持股明顯下降",
                    "detail": f"單日變動 {diff_1d:+.3f} 百分點（閾值 <= {thresholds['northbound_1d_drop_pp']}）",
                }
            )
        elif triggered_win:
            signals.append(
                {
                    "code": "NORTHBOUND_DROP",
                    "level": "medium",
                    "label": "北水區間持股明顯下降",
                    "detail": f"近10筆區間變動 {diff_win:+.3f} 百分點（閾值 <= {thresholds['northbound_window_drop_pp']}）",
                }
            )
    else:
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "info",
                "label": "北水資料缺失",
                "detail": northbound.get("reason") or "資料缺失",
            }
        )

    div_limit = int(thresholds["upcoming_dividend_days"])
    for div in dividends:
        ex_dt = _parse_iso_date(div.get("ex_date"))
        if ex_dt is None:
            continue
        days_left = (ex_dt - ref_date).days
        if 0 <= days_left <= div_limit:
            when = "今日除淨" if days_left == 0 else f"{days_left} 日後除淨"
            signals.append(
                {
                    "code": "UPCOMING_DIVIDEND",
                    "level": "medium",
                    "label": "臨近除淨",
                    "detail": f"{when}（{div.get('ex_date')}）{div.get('statement') or ''}".strip(),
                }
            )

    earn_limit = int(thresholds["upcoming_earnings_days"])
    for earn in earnings:
        e_dt = _parse_iso_date(earn.get("earnings_date"))
        if e_dt is None:
            continue
        days_left = (e_dt - ref_date).days
        if 0 <= days_left <= earn_limit:
            when = "今日公佈業績" if days_left == 0 else f"{days_left} 日後公佈業績"
            signals.append(
                {
                    "code": "UPCOMING_EARNINGS",
                    "level": "medium",
                    "label": "臨近業績",
                    "detail": f"{when}（{earn.get('earnings_date')} {earn.get('period_text') or ''}）".strip(),
                }
            )

    if news.get("status") != "ok":
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "info",
                "label": "新聞資料缺失",
                "detail": news.get("reason") or "資料缺失",
            }
        )

    if dividend_errors:
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "info",
                "label": "除淨日曆部分缺失",
                "detail": f"資料缺失：{len(dividend_errors)} 日查詢失敗",
            }
        )
    if earnings_errors:
        signals.append(
            {
                "code": "DATA_MISSING",
                "level": "info",
                "label": "業績日曆部分缺失",
                "detail": f"資料缺失：{len(earnings_errors)} 區間查詢失敗",
            }
        )

    levels = {s["level"] for s in signals}
    if "high" in levels:
        overall = "high"
    elif "medium" in levels:
        overall = "medium"
    else:
        overall = "low"

    return overall, signals
