"""Unit tests for HK Risk Table scripts."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts.futu_client import (
    FutuAuthExpiredError,
    fetch_dividend_calendar,
    run_futu_json,
)
from scripts.git_publish import publish_docs
from scripts.risk_engine import (
    DEFAULT_THRESHOLDS,
    evaluate_risk_signals,
    process_kline,
    process_news,
    process_quote,
    process_stock_connect,
)
from scripts.security_scan import SecurityScanError, scan_docs


class TestFutuClientSecurity(unittest.TestCase):
    def test_forbidden_subcommands_blocked(self) -> None:
        for cmd in ("order", "crypto", "sim", "watchlist", "deal", "account", "position"):
            with self.assertRaises(PermissionError):
                run_futu_json([cmd])

    def test_unknown_subcommand_blocked(self) -> None:
        with self.assertRaises(PermissionError):
            run_futu_json(["unknown-cmd"])

    @patch("scripts.futu_client.resolve_futu_executable", return_value="futu")
    @patch("scripts.futu_client.subprocess.run")
    def test_auth_expired_detection(self, mock_run, _mock_exe) -> None:
        mock_run.return_value.returncode = 1
        mock_run.return_value.stdout = ""
        mock_run.return_value.stderr = "Error: OAuth token expired (401)"
        with self.assertRaises(FutuAuthExpiredError) as ctx:
            run_futu_json(["quote", "HK.00006"])
        self.assertEqual(str(ctx.exception), "需要重新登入")

    @patch("scripts.futu_client.run_futu_json")
    def test_dividend_calendar_empty_day_and_ignores_record_date(self, mock_futu) -> None:
        mock_futu.side_effect = [
            {"pagination": {"completed": True}},
            {
                "data": {
                    "items": [
                        {
                            "code": "HK.00006",
                            "ex_date": "2026-12-14",
                            "dividend_payable_date": "2027-01-05",
                            "record_date": "2026-12-15",
                            "statement": "0.78 HKD Dividend Per Share",
                        }
                    ]
                },
                "pagination": {"completed": True},
            },
        ]
        events, errors = fetch_dividend_calendar(
            {"HK.00006"}, start_date=date(2026, 12, 12), days=1
        )
        self.assertEqual(errors, [])
        self.assertEqual(len(events["HK.00006"]), 1)
        self.assertNotIn("record_date", events["HK.00006"][0])


class TestRiskEngine(unittest.TestCase):
    def test_process_quote_and_missing(self) -> None:
        q = process_quote(
            {
                "code": "HK.00006",
                "tc_name": "電能實業",
                "last_price": 66.0,
                "prev_close_price": 70.0,
                "high_price": 69.5,
                "low_price": 65.8,
                "amplitude": 5.29,
                "volume": 3000000,
                "turnover_rate": 0.14,
                "suspension": False,
                "sec_status": "NORMAL",
                "data_time": 1796976479000,
            }
        )
        self.assertEqual(q["status"], "ok")
        self.assertAlmostEqual(q["daily_change_pct"], -5.71)
        self.assertIn("HKT", q["data_time_hkt"])

        missing = process_quote({"last_price": 66.0})
        self.assertEqual(missing["status"], "missing")
        self.assertIn("資料缺失", missing["reason"])

    def test_process_kline_25_bars(self) -> None:
        bars = []
        for i in range(25):
            bars.append(
                {
                    "date": 20261101 + i,
                    "close_price": 100.0 if i < 24 else 90.0,
                    "volume": 1000 if i < 24 else 3000,
                }
            )
        k = process_kline(bars)
        self.assertEqual(k["status"], "ok")
        self.assertAlmostEqual(k["five_day_change_pct"], -10.0)
        self.assertAlmostEqual(k["volume_ratio_20d"], 3.0)

        short_k = process_kline(bars[:4])
        self.assertEqual(short_k["status"], "missing")
        self.assertIn("資料缺失", short_k["reason"])

    def test_process_stock_connect_and_news(self) -> None:
        nb = process_stock_connect(
            [
                {
                    "timestamp": 1796832000,
                    "hold_ratio": "8.00",
                    "net_buy_shares": -100000,
                    "net_buy_amount": "-6500000.5",
                    "hold_cost": "60.0",
                    "hold_shares": 1000000,
                },
                {
                    "timestamp": 1796745600,
                    "hold_ratio": "8.50",
                    "net_buy_shares": 50000,
                    "net_buy_amount": "3200000.0",
                },
            ]
        )
        self.assertEqual(nb["status"], "ok")
        self.assertAlmostEqual(nb["hold_ratio_1d_diff"], -0.5)
        self.assertEqual(nb["latest"]["date_hkt"], "2026-12-10")
        self.assertNotIn("hold_cost", nb["latest"])
        self.assertNotIn("hold_shares", nb["latest"])

        news = process_news(
            [
                {
                    "title": "測試新聞",
                    "publish_time": 1796114322000,
                    "source": "AASTOCKS",
                    "url": "https://example.com/1",
                    "content": "<p>secret body</p>",
                    "abstract": "summary",
                }
            ]
        )
        self.assertEqual(news["status"], "ok")
        self.assertNotIn("content", news["items"][0])
        self.assertNotIn("abstract", news["items"][0])

    def test_evaluate_risk_signals(self) -> None:
        q = process_quote(
            {
                "last_price": 66.0,
                "prev_close_price": 70.0,
                "high_price": 69.5,
                "low_price": 65.8,
                "amplitude": 5.29,
                "volume": 3000000,
                "turnover_rate": 0.14,
                "suspension": True,
                "sec_status": "SUSPENDED",
                "data_time": 1796976479000,
            }
        )
        k = {"status": "ok", "five_day_change_pct": -6.0, "volume_ratio_20d": 2.5}
        nb = {"status": "ok", "hold_ratio_1d_diff": -0.4, "hold_ratio_window_diff": -0.6}
        news = {"status": "ok", "items": []}
        level, signals = evaluate_risk_signals(
            quote=q,
            kline=k,
            northbound=nb,
            news=news,
            dividends=[{"ex_date": "2026-12-14", "dividend_payable_date": "2027-01-05", "statement": "0.5 HKD"}],
            earnings=[{"earnings_date": "2026-12-15", "period_text": "2026Q4"}],
            dividend_errors=[],
            earnings_errors=[],
            thresholds=DEFAULT_THRESHOLDS,
            ref_date=date(2026, 12, 11),
        )
        self.assertEqual(level, "high")
        codes = {s["code"] for s in signals}
        self.assertTrue(
            {
                "SUSPENDED",
                "DAILY_DROP",
                "FIVE_DAY_DROP",
                "VOLUME_SPIKE",
                "NORTHBOUND_DROP",
                "UPCOMING_DIVIDEND",
                "UPCOMING_EARNINGS",
            }.issubset(codes)
        )


class TestSecurityScan(unittest.TestCase):
    def test_scan_blocks_sensitive_strings_and_bad_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            (docs / "index.html").write_text("<html><body>OK</body></html>", encoding="utf-8")
            (docs / "data.json").write_text(
                json.dumps({"stocks": [], "secret_note": "my_token_123"}),
                encoding="utf-8",
            )
            with self.assertRaises(SecurityScanError):
                scan_docs(docs)

            # Test shares / cost / 賬戶號碼
            for bad in ("shares", "cost", "賬戶號碼"):
                (docs / "data.json").write_text(
                    json.dumps({"stocks": [], "note": bad}, ensure_ascii=False),
                    encoding="utf-8",
                )
                with self.assertRaises(SecurityScanError):
                    scan_docs(docs)
                with self.assertRaises(SecurityScanError):
                    publish_docs(root)

            # Test unexpected extra file
            (docs / "data.json").write_text(json.dumps({"stocks": []}), encoding="utf-8")
            (docs / "extra.txt").write_text("nope", encoding="utf-8")
            with self.assertRaises(SecurityScanError):
                scan_docs(docs)


if __name__ == "__main__":
    unittest.main()
