"""Read-only Futu CLI wrapper using subprocess with strict command allowlisting."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ALLOWED_SUBCOMMANDS = frozenset(
    {
        "quote",
        "kline",
        "stock-connect-hold-ratio",
        "dividend-calendar",
        "earnings-calendar",
        "news-by-security",
    }
)

FORBIDDEN_SUBCOMMANDS = frozenset(
    {
        "order",
        "crypto",
        "sim",
        "watchlist",
        "deal",
        "account",
        "position",
        "auth",
        "config",
    }
)

AUTH_ERROR_PATTERNS = (
    re.compile(r"\b(unauthorized|unauthenticated|expired|401)\b", re.IGNORECASE),
    re.compile(r"\b(invalid_token|token_expired|oauth|re-?login|not logged in)\b", re.IGNORECASE),
    re.compile(r"token", re.IGNORECASE),
)

SENSITIVE_SANITIZE_PATTERN = re.compile(
    r"(token|password|secret|bearer\s+\S+)", re.IGNORECASE
)


class FutuClientError(RuntimeError):
    """Base error for Futu CLI invocation failures."""


class FutuAuthExpiredError(FutuClientError):
    """Raised when Futu CLI authorization has expired or requires re-login."""

    def __init__(self) -> None:
        super().__init__("需要重新登入")


def resolve_futu_executable() -> str:
    """Locate the futu CLI binary without inspecting ~/.futu/."""
    found = shutil.which("futu")
    if found:
        return found
    fallback = Path.home() / "AppData" / "Local" / "FutuCLI" / "bin" / "futu.exe"
    if fallback.is_file():
        return str(fallback)
    raise FutuClientError("找不到 futu CLI 執行檔，請確認已安裝並加入 PATH")


def _validate_subcommand(args: list[str]) -> None:
    if not args:
        raise ValueError("Missing Futu CLI subcommand")
    subcommand = args[0].strip().lower()
    if subcommand in FORBIDDEN_SUBCOMMANDS:
        raise PermissionError(f"Forbidden Futu CLI subcommand: {subcommand}")
    if subcommand not in ALLOWED_SUBCOMMANDS:
        raise PermissionError(f"Unallowed Futu CLI subcommand: {subcommand}")


def _is_auth_error(text: str) -> bool:
    return any(pattern.search(text) for pattern in AUTH_ERROR_PATTERNS)


def _sanitize_error_text(raw_text: str) -> str:
    """Extract a concise, non-sensitive error reason suitable for logs and UI."""
    first_line = ""
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("Usage:", "Examples:", "Flags:", "Global Flags:")):
            first_line = stripped
            break
    if not first_line:
        return "Futu CLI 指令執行失敗"
    cleaned = SENSITIVE_SANITIZE_PATTERN.sub("[REDACTED]", first_line)
    return cleaned[:200]


def run_futu_json(args: list[str], timeout: int = 30) -> Any:
    """Execute an allowed read-only Futu CLI command with `-f json` and parse JSON."""
    _validate_subcommand(args)
    exe = resolve_futu_executable()

    cmd = [exe, *args]
    if "-f" not in cmd and "--format" not in cmd:
        cmd.extend(["-f", "json"])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise FutuClientError(f"指令逾時（{timeout}秒）：{args[0]}") from exc
    except OSError as exc:
        raise FutuClientError(f"無法執行 futu CLI：{exc}") from exc

    combined_err = "\n".join(part for part in (proc.stderr, proc.stdout) if part).strip()
    if proc.returncode != 0:
        if _is_auth_error(combined_err):
            raise FutuAuthExpiredError()
        raise FutuClientError(_sanitize_error_text(combined_err))

    stdout = (proc.stdout or "").strip()
    if not stdout:
        if _is_auth_error(proc.stderr or ""):
            raise FutuAuthExpiredError()
        raise FutuClientError(f"指令無輸出：{args[0]}")

    try:
        return json.loads(stdout)
    except json.JSONDecodeError as exc:
        if _is_auth_error(stdout + "\n" + (proc.stderr or "")):
            raise FutuAuthExpiredError() from exc
        raise FutuClientError(f"JSON 解析失敗：{args[0]}") from exc


def fetch_quote(code: str) -> dict[str, Any]:
    """Fetch quote snapshot for a single stock code."""
    data = run_futu_json(["quote", code, "-f", "json"])
    if not isinstance(data, list) or not data:
        raise FutuClientError(f"quote 回傳為空：{code}")
    for item in data:
        if isinstance(item, dict) and item.get("code") == code:
            return item
    if isinstance(data[0], dict):
        return data[0]
    raise FutuClientError(f"quote 格式異常：{code}")


def fetch_kline(code: str, num: int = 25, autype: int = 0) -> list[dict[str, Any]]:
    """Fetch latest daily K-line bars for a stock."""
    data = run_futu_json(
        ["kline", code, "-n", str(num), "--autype", str(autype), "-f", "json"]
    )
    if not isinstance(data, dict) or not isinstance(data.get("kline_list"), list):
        raise FutuClientError(f"kline 回傳格式異常：{code}")
    return [bar for bar in data["kline_list"] if isinstance(bar, dict)]


def fetch_stock_connect(code: str, limit: int = 10) -> list[dict[str, Any]]:
    """Fetch Stock Connect holding ratio history for a stock."""
    data = run_futu_json(
        ["stock-connect-hold-ratio", code, "--limit", str(limit), "-f", "json"]
    )
    if not isinstance(data, dict):
        raise FutuClientError(f"stock-connect-hold-ratio 回傳格式異常：{code}")
    inner = data.get("data")
    if not isinstance(inner, dict):
        raise FutuClientError(f"stock-connect-hold-ratio 缺少 data 欄位：{code}")
    items = inner.get("items")
    if items is None:
        return []
    if not isinstance(items, list):
        raise FutuClientError(f"stock-connect-hold-ratio items 格式異常：{code}")
    return [item for item in items if isinstance(item, dict)]


def fetch_news(code: str, page_size: int = 5) -> list[dict[str, Any]]:
    """Fetch recent security news (caller must strip content)."""
    data = run_futu_json(
        [
            "news-by-security",
            "--symbol",
            code,
            "--page-size",
            str(page_size),
            "-f",
            "json",
        ]
    )
    if not isinstance(data, dict):
        raise FutuClientError(f"news-by-security 回傳格式異常：{code}")
    inner = data.get("data")
    if not isinstance(inner, dict):
        raise FutuClientError(f"news-by-security 缺少 data 欄位：{code}")
    items = inner.get("items")
    if items is None:
        return []
    if not isinstance(items, list):
        raise FutuClientError(f"news-by-security items 格式異常：{code}")
    return [item for item in items if isinstance(item, dict)]


def fetch_dividend_calendar(
    target_codes: set[str],
    start_date: date,
    days: int = 14,
    page_size: int = 200,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Query HK dividend-calendar day-by-day for the next `days` days (inclusive).

    Returns (events_by_code, error_messages). Ignores `record_date`.
    """
    events_by_code: dict[str, list[dict[str, Any]]] = {c: [] for c in target_codes}
    seen: set[tuple[str, str, str]] = set()
    errors: list[str] = []

    for offset in range(days + 1):
        query_date = (start_date + timedelta(days=offset)).isoformat()
        page_flag: str | None = None
        for _ in range(10):
            cmd = [
                "dividend-calendar",
                "--market",
                "HK",
                "--date",
                query_date,
                "--page-size",
                str(page_size),
                "-f",
                "json",
            ]
            if page_flag:
                cmd.extend(["--page-flag", page_flag])

            try:
                resp = run_futu_json(cmd)
            except FutuAuthExpiredError:
                raise
            except FutuClientError as exc:
                errors.append(f"{query_date}: {exc}")
                break

            if not isinstance(resp, dict):
                errors.append(f"{query_date}: dividend-calendar 格式異常")
                break

            data_obj = resp.get("data")
            if data_obj is None:
                if isinstance(resp.get("pagination"), dict):
                    items = []
                else:
                    errors.append(f"{query_date}: dividend-calendar 格式異常")
                    break
            elif not isinstance(data_obj, dict):
                errors.append(f"{query_date}: dividend-calendar 格式異常")
                break
            else:
                items = data_obj.get("items") or []
                if not isinstance(items, list):
                    errors.append(f"{query_date}: dividend-calendar items 格式異常")
                    break

            for item in items:
                if not isinstance(item, dict):
                    continue
                code = item.get("code")
                if code not in target_codes:
                    continue
                ex_date = item.get("ex_date")
                payable = item.get("dividend_payable_date")
                statement = item.get("statement")
                dedup_key = (str(code), str(ex_date or ""), str(statement or ""))
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                events_by_code[code].append(
                    {
                        "ex_date": ex_date,
                        "dividend_payable_date": payable,
                        "statement": statement,
                    }
                )

            pagination = resp.get("pagination") or {}
            completed = pagination.get("completed", True)
            next_flag = pagination.get("page_flag")
            if completed or not next_flag:
                break
            page_flag = str(next_flag)

    return events_by_code, errors


def fetch_earnings_calendar(
    target_codes: set[str],
    start_date: date,
    days: int = 30,
    count: int = 500,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Query HK earnings-calendar in <=7-day inclusive chunks over `days` days."""
    events_by_code: dict[str, list[dict[str, Any]]] = {c: [] for c in target_codes}
    seen: set[tuple[str, str, str]] = set()
    errors: list[str] = []

    end_limit = start_date + timedelta(days=days)
    cursor = start_date
    while cursor <= end_limit:
        chunk_end = min(end_limit, cursor + timedelta(days=6))
        cmd = [
            "earnings-calendar",
            "--market",
            "HK",
            "--begin-date",
            cursor.isoformat(),
            "--end-date",
            chunk_end.isoformat(),
            "--count",
            str(count),
            "-f",
            "json",
        ]
        try:
            resp = run_futu_json(cmd)
        except FutuAuthExpiredError:
            raise
        except FutuClientError as exc:
            errors.append(f"{cursor.isoformat()}~{chunk_end.isoformat()}: {exc}")
            cursor = chunk_end + timedelta(days=1)
            continue

        if not isinstance(resp, dict):
            errors.append(f"{cursor.isoformat()}~{chunk_end.isoformat()}: 格式異常")
            cursor = chunk_end + timedelta(days=1)
            continue

        items = resp.get("items") or []
        if not isinstance(items, list):
            errors.append(f"{cursor.isoformat()}~{chunk_end.isoformat()}: items 格式異常")
            cursor = chunk_end + timedelta(days=1)
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            code = item.get("code")
            if code not in target_codes:
                continue
            e_date = item.get("earnings_date")
            period = item.get("period_text")
            dedup_key = (str(code), str(e_date or ""), str(period or ""))
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            events_by_code[code].append(
                {
                    "earnings_date": e_date,
                    "period_text": period,
                    "pub_type": item.get("pub_type"),
                    "published": item.get("published"),
                }
            )

        cursor = chunk_end + timedelta(days=1)

    return events_by_code, errors
