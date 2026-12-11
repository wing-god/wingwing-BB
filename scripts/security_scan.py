"""Pre-publish security scanner for docs/ directory."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ALLOWED_DOCS_FILES = frozenset({"index.html", "data.json"})

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("token", re.compile(r"token", re.IGNORECASE)),
    ("shares", re.compile(r"shares", re.IGNORECASE)),
    ("cost", re.compile(r"cost", re.IGNORECASE)),
    ("賬戶號碼", re.compile(r"賬戶號碼")),
    ("帳戶號碼", re.compile(r"帳戶號碼")),
    ("帳號", re.compile(r"帳號")),
    ("password", re.compile(r"password", re.IGNORECASE)),
    ("secret", re.compile(r"secret", re.IGNORECASE)),
    ("record_date", re.compile(r"record_date", re.IGNORECASE)),
    ("hold_shares", re.compile(r"hold_shares", re.IGNORECASE)),
    ("hold_cost", re.compile(r"hold_cost", re.IGNORECASE)),
]


class SecurityScanError(RuntimeError):
    """Raised when docs/ contains forbidden files, fields, or sensitive strings."""


def _validate_data_json_structure(data: Any) -> list[str]:
    violations: list[str] = []
    if not isinstance(data, dict):
        return ["data.json 根節點必須為 JSON 物件"]

    stocks = data.get("stocks")
    if isinstance(stocks, list):
        for stock in stocks:
            if not isinstance(stock, dict):
                continue
            code = stock.get("code", "?")
            news = stock.get("news") or {}
            for item in news.get("items") or []:
                if isinstance(item, dict):
                    if "content" in item:
                        violations.append(f"{code}: news 不可包含 content 欄位")
                    if "abstract" in item:
                        violations.append(f"{code}: news 不可包含 abstract 欄位")
            for div in stock.get("dividends") or []:
                if isinstance(div, dict) and "record_date" in div:
                    violations.append(f"{code}: dividends 不可包含 record_date 欄位")
    return violations


def scan_docs(docs_dir: Path) -> None:
    """Verify docs/ contains only allowed files and zero sensitive strings."""
    if not docs_dir.is_dir():
        raise SecurityScanError(f"docs 資料夾不存在：{docs_dir}")

    entries = list(docs_dir.iterdir())
    unexpected = [
        p.name for p in entries if not p.is_file() or p.name not in ALLOWED_DOCS_FILES
    ]
    if unexpected:
        raise SecurityScanError(
            f"docs/ 僅允許存放 index.html 與 data.json，發現不允許項目：{', '.join(unexpected)}"
        )

    findings: list[str] = []
    for file_path in sorted(entries):
        try:
            text = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SecurityScanError(f"無法讀取 {file_path}：{exc}") from exc

        for label, pattern in FORBIDDEN_PATTERNS:
            for line_no, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    findings.append(
                        f"{file_path.name}:{line_no} 命中敏感字串 '{label}'"
                    )

        if file_path.name == "data.json":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                findings.append(f"data.json JSON 格式錯誤：{exc}")
            else:
                findings.extend(_validate_data_json_structure(parsed))

    if findings:
        raise SecurityScanError(
            "發佈前安全掃描失敗，已中止：\n" + "\n".join(f"  - {f}" for f in findings)
        )
