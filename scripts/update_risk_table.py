"""Main entrypoint for generating and publishing the daily HK stock risk table."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.futu_client import (
    FutuAuthExpiredError,
    FutuClientError,
    fetch_dividend_calendar,
    fetch_earnings_calendar,
    fetch_kline,
    fetch_news,
    fetch_quote,
    fetch_stock_connect,
)
from scripts.git_publish import GitPublishError, publish_docs
from scripts.risk_engine import (
    evaluate_risk_signals,
    merge_thresholds,
    process_kline,
    process_news,
    process_quote,
    process_stock_connect,
)
from scripts.security_scan import SecurityScanError, scan_docs

HKT = timezone(timedelta(hours=8))


def setup_logging(logs_dir: Path, verbose: bool = False) -> logging.Logger:
    logs_dir.mkdir(parents=True, exist_ok=True)
    today_str = datetime.now(tz=HKT).strftime("%Y-%m-%d")
    log_file = logs_dir / f"risk_table_{today_str}.log"

    level = logging.DEBUG if verbose else logging.INFO
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    return logging.getLogger("update_risk_table")


def load_holdings(config_path: Path) -> list[str]:
    if not config_path.is_file():
        raise FileNotFoundError(f"找不到持股設定檔：{config_path}")
    data = json.loads(config_path.read_text(encoding="utf-8"))
    raw_holdings = data.get("holdings")
    if not isinstance(raw_holdings, list) or not raw_holdings:
        raise ValueError("holdings.json 必須包含非空的 holdings 陣列")

    codes: list[str] = []
    seen: set[str] = set()
    for entry in raw_holdings:
        if not isinstance(entry, dict) or not entry.get("code"):
            raise ValueError("holdings 項目缺少 code 欄位")
        code = str(entry["code"]).strip().upper()
        if code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def load_thresholds(config_path: Path) -> dict[str, float | int]:
    if not config_path.is_file():
        return merge_thresholds(None)
    data = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("thresholds.json 必須為 JSON 物件")
    return merge_thresholds(data)


def _atomic_write_json(target_path: Path, scratch_dir: Path, payload: dict[str, Any]) -> None:
    scratch_dir.mkdir(parents=True, exist_ok=True)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = scratch_dir / f".tmp_{target_path.name}.{os.getpid()}"
    content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target_path)


def build_risk_payload(
    codes: list[str],
    thresholds: dict[str, float | int],
    logger: logging.Logger,
) -> tuple[dict[str, Any], bool]:
    now_hkt = datetime.now(tz=HKT)
    ref_date = now_hkt.date()
    target_set = set(codes)

    auth_expired = False
    dividend_map: dict[str, list[dict[str, Any]]] = {c: [] for c in codes}
    earnings_map: dict[str, list[dict[str, Any]]] = {c: [] for c in codes}
    dividend_errors: list[str] = []
    earnings_errors: list[str] = []

    logger.info("查詢未來 14 日除淨日曆...")
    try:
        dividend_map, dividend_errors = fetch_dividend_calendar(
            target_set, start_date=ref_date, days=14
        )
    except FutuAuthExpiredError:
        auth_expired = True
        dividend_errors = ["需要重新登入"]
        logger.error("Futu 授權過期（除淨日曆）：需要重新登入")

    if not auth_expired:
        logger.info("查詢未來 30 日業績日曆...")
        try:
            earnings_map, earnings_errors = fetch_earnings_calendar(
                target_set, start_date=ref_date, days=30, count=500
            )
        except FutuAuthExpiredError:
            auth_expired = True
            earnings_errors = ["需要重新登入"]
            logger.error("Futu 授權過期（業績日曆）：需要重新登入")
    else:
        earnings_errors = ["需要重新登入"]

    stocks_out: list[dict[str, Any]] = []
    for code in codes:
        logger.info("處理持股：%s", code)
        if auth_expired:
            quote_res = process_quote(None, "需要重新登入")
            kline_res = process_kline(None, "需要重新登入")
            nb_res = process_stock_connect(None, "需要重新登入")
            news_res = process_news(None, "需要重新登入")
        else:
            raw_quote, quote_err = None, None
            try:
                raw_quote = fetch_quote(code)
            except FutuAuthExpiredError:
                auth_expired = True
                quote_err = "需要重新登入"
                logger.error("Futu 授權過期（%s quote）：需要重新登入", code)
            except FutuClientError as exc:
                quote_err = str(exc)
                logger.warning("%s quote 失敗：%s", code, exc)
            quote_res = process_quote(raw_quote, quote_err)

            raw_kline, kline_err = None, None
            if auth_expired:
                kline_err = "需要重新登入"
            else:
                try:
                    raw_kline = fetch_kline(code, num=25, autype=0)
                except FutuAuthExpiredError:
                    auth_expired = True
                    kline_err = "需要重新登入"
                    logger.error("Futu 授權過期（%s kline）：需要重新登入", code)
                except FutuClientError as exc:
                    kline_err = str(exc)
                    logger.warning("%s kline 失敗：%s", code, exc)
            kline_res = process_kline(raw_kline, kline_err)

            raw_nb, nb_err = None, None
            if auth_expired:
                nb_err = "需要重新登入"
            else:
                try:
                    raw_nb = fetch_stock_connect(code, limit=10)
                except FutuAuthExpiredError:
                    auth_expired = True
                    nb_err = "需要重新登入"
                    logger.error("Futu 授權過期（%s stock-connect）：需要重新登入", code)
                except FutuClientError as exc:
                    nb_err = str(exc)
                    logger.warning("%s stock-connect 失敗：%s", code, exc)
            nb_res = process_stock_connect(raw_nb, nb_err)

            raw_news, news_err = None, None
            if auth_expired:
                news_err = "需要重新登入"
            else:
                try:
                    raw_news = fetch_news(code, page_size=5)
                except FutuAuthExpiredError:
                    auth_expired = True
                    news_err = "需要重新登入"
                    logger.error("Futu 授權過期（%s news）：需要重新登入", code)
                except FutuClientError as exc:
                    news_err = str(exc)
                    logger.warning("%s news 失敗：%s", code, exc)
            news_res = process_news(raw_news, news_err)

        stock_divs = sorted(
            dividend_map.get(code, []),
            key=lambda d: str(d.get("ex_date") or ""),
        )
        stock_earns = sorted(
            earnings_map.get(code, []),
            key=lambda e: str(e.get("earnings_date") or ""),
        )

        risk_level, signals = evaluate_risk_signals(
            quote=quote_res,
            kline=kline_res,
            northbound=nb_res,
            news=news_res,
            dividends=stock_divs,
            earnings=stock_earns,
            dividend_errors=dividend_errors,
            earnings_errors=earnings_errors,
            thresholds=thresholds,
            ref_date=ref_date,
        )

        stock_name = quote_res.get("name") or kline_res.get("name") or "未知名稱"
        stocks_out.append(
            {
                "code": code,
                "name": stock_name,
                "risk_level": "error" if auth_expired else risk_level,
                "signals": (
                    [
                        {
                            "code": "AUTH_EXPIRED",
                            "level": "high",
                            "label": "需要重新登入",
                            "detail": "Futu CLI 授權已過期，需要重新登入",
                        }
                    ]
                    if auth_expired
                    else signals
                ),
                "quote": quote_res,
                "kline": kline_res,
                "northbound": nb_res,
                "dividends": stock_divs,
                "earnings": stock_earns,
                "news": news_res,
            }
        )

    payload: dict[str, Any] = {
        "updated_at_hkt": now_hkt.strftime("%Y-%m-%d %H:%M:%S HKT"),
        "updated_date_hkt": ref_date.isoformat(),
        "auth_status": "expired" if auth_expired else "ok",
        "auth_message": "需要重新登入" if auth_expired else None,
        "calendar_status": {
            "dividend_errors": dividend_errors,
            "earnings_errors": earnings_errors,
        },
        "rules": thresholds,
        "stocks": stocks_out,
    }
    return payload, auth_expired


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="更新並發佈港股每日風險表")
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="只產生 docs/data.json 與進行安全掃描，不執行 git add/commit/push",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="輸出詳細 DEBUG 日誌",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logs_dir = REPO_ROOT / "logs"
    logger = setup_logging(logs_dir, verbose=args.verbose)
    logger.info("===== 開始更新港股每日風險表 =====")

    try:
        holdings_path = REPO_ROOT / "config" / "holdings.json"
        thresholds_path = REPO_ROOT / "config" / "thresholds.json"
        codes = load_holdings(holdings_path)
        thresholds = load_thresholds(thresholds_path)
        logger.info("已載入 %d 隻持股：%s", len(codes), ", ".join(codes))
    except Exception as exc:
        logger.exception("讀取設定失敗：%s", exc)
        return 1

    payload, auth_expired = build_risk_payload(codes, thresholds, logger)

    docs_dir = REPO_ROOT / "docs"
    data_json_path = docs_dir / "data.json"
    _atomic_write_json(data_json_path, logs_dir, payload)
    logger.info("已寫入 %s", data_json_path)

    try:
        if args.no_push:
            scan_docs(docs_dir)
            logger.info("--no-push 模式：安全掃描通過，略過 git 發佈。")
        else:
            publish_docs(REPO_ROOT)
    except SecurityScanError as exc:
        logger.error("%s", exc)
        return 1
    except GitPublishError as exc:
        logger.error("Git 發佈失敗：%s", exc)
        return 1

    if auth_expired:
        logger.error("更新完成但 Futu 授權過期：需要重新登入")
        return 2

    logger.info("===== 港股每日風險表更新完成 =====")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
