(function () {
  var RISK = { high: "高風險", medium: "注意", low: "正常", error: "需要重新登入" };

  function num(v) {
    if (v === null || v === undefined || v === "") return "";
    var n = Number(v);
    return Number.isNaN(n) ? "" : Math.round(n * 10000) / 10000;
  }

  function cell(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "number") return String(v);
    var s = String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    if (/[",\r\n]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function toCsv(rows) {
    return rows.map(function (r) { return r.map(cell).join(","); }).join("\r\n");
  }

  function stamp() {
    var d = new Date();
    function p(x) { return (x < 10 ? "0" : "") + x; }
    return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "_" + p(d.getHours()) + p(d.getMinutes());
  }

  function download(name, rows) {
    var blob = new Blob(["\ufeff" + toCsv(rows)], { type: "text/csv;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(url); a.remove(); }, 800);
  }

  async function getJson(path, optional) {
    try {
      var r = await fetch(path + "?t=" + Date.now(), { cache: "no-store" });
      if (!r.ok) throw new Error("HTTP " + r.status);
      return await r.json();
    } catch (e) {
      if (optional) return null;
      throw e;
    }
  }

  function periodText(fi) {
    if (!fi || !fi.periods) return "";
    var seen = [];
    Object.keys(fi.periods).forEach(function (k) {
      if (k === "4") return;
      var p = fi.periods[k];
      var t = "FY" + p.fiscal_year + " " + (p.currency || "");
      if (seen.indexOf(t) < 0) seen.push(t);
    });
    return seen.join(" / ");
  }

  async function exportSummary() {
    var risk = await getJson("./data.json", false);
    var fund = await getJson("./fundamentals.json", true);
    var fs = (fund && fund.stocks) || {};
    var head = [
      "代號", "名稱", "風險等級", "風險訊號", "基本面警示",
      "現價", "昨收", "當日升跌%", "近5日升跌%", "量比(20日)", "換手率%",
      "北水持股%", "北水單日變動(百分點)", "北水淨買入額(港元)",
      "股息率TTM%", "每股股息TTM", "PB", "PE TTM", "對淨資產溢價(+)折讓(-)%", "派息比率%",
      "自由現金流覆蓋x", "減值/減值前利潤%(銀行)", "總負債/總資產%", "近12月派息變化%",
      "股價位置%", "息率位置%", "財報期別", "資料缺失備註",
      "風險資料更新時間", "基本面更新時間"
    ];
    var rows = [head];
    (risk.stocks || []).forEach(function (s) {
      var q = s.quote || {}, k = s.kline || {}, nb = s.northbound || {}, nl = nb.latest || {};
      var f = fs[s.code] || {};
      var sn = f.snapshot || {}, fi = f.financials || {}, dt = f.dividend_trend || {}, ps = f.position || {};
      var sig = (s.signals || [])
        .filter(function (x) { return String(x.label || "").indexOf("北水資料缺失") !== 0; })
        .map(function (x) { return x.label + "：" + x.detail; }).join("；");
      var fal = (f.alerts || []).map(function (x) { return x.label + "：" + x.detail; }).join("；");
      var notes = [];
      if (q.status && q.status !== "ok") notes.push("報價：" + (q.reason || "缺失"));
      if (k.status && k.status !== "ok") notes.push("K線：" + (k.reason || "缺失"));
      if (nb.status && nb.status !== "ok") notes.push("北水：無資料");
      if (fi.missing && fi.missing.length) notes.push("基本面缺：" + fi.missing.join("、"));
      if (f.status && f.status !== "ok") notes.push("基本面：" + (f.reason || "缺失"));
      var payout = (fi.payout_ratio_pct !== undefined && fi.payout_ratio_pct !== null) ? fi.payout_ratio_pct : sn.payout_ratio_pct;
      rows.push([
        s.code, s.name || sn.name || "", RISK[s.risk_level] || s.risk_level || "", sig, fal,
        num(q.last_price), num(q.prev_close_price), num(q.daily_change_pct), num(k.five_day_change_pct),
        num(k.volume_ratio_20d), num(q.turnover_rate),
        num(nl.hold_ratio), num(nb.hold_ratio_1d_diff), num(nl.net_buy_amount),
        num(sn.dividend_yield_ttm), num(sn.dividend_ttm), num(sn.pb), sn.is_trust ? "" : num(sn.pe_ttm), num(sn.nav_discount_pct), num(payout),
        fi.is_bank ? "" : num(fi.fcf_coverage), num(fi.impairment_ratio_pct), num(fi.debt_to_assets_pct), num(dt.change_pct),
        num(ps.price_percentile), num(ps.yield_percentile), periodText(fi), notes.join("；"),
        risk.updated_at_hkt || "", (fund && fund.updated_at_hkt) || ""
      ]);
    });
    download("hk_summary_" + stamp() + ".csv", rows);
  }

  async function exportEvents() {
    var risk = await getJson("./data.json", false);
    var rows = [["代號", "名稱", "類型", "日期／時間", "內容", "來源／備註", "連結"]];
    (risk.stocks || []).forEach(function (s) {
      (s.dividends || []).forEach(function (d) {
        rows.push([s.code, s.name || "", "除淨", d.ex_date || "", d.statement || "", "派息日 " + (d.dividend_payable_date || "-"), ""]);
      });
      (s.earnings || []).forEach(function (e) {
        rows.push([s.code, s.name || "", "業績", e.earnings_date || "", e.period_text || "", (e.pub_type || "-") + (e.published ? "（已公佈）" : "（未公佈）"), ""]);
      });
      var items = (s.news && s.news.items) || [];
      items.forEach(function (n) {
        rows.push([s.code, s.name || "", "新聞", n.publish_time_hkt || "", n.title || "", n.source || "", n.url || ""]);
      });
    });
    download("hk_events_" + stamp() + ".csv", rows);
  }

  async function exportHistory() {
    var h = await getJson("./history.json", true);
    if (!h || !h.records) { alert("暫時沒有歷史資料（history.json）。"); return; }
    var rows = [["代號", "日期", "現價", "股息率TTM%", "PB", "PE TTM", "對淨資產%", "派息比率%", "自由現金流覆蓋x", "近12月派息變化%"]];
    Object.keys(h.records).sort().forEach(function (code) {
      h.records[code].forEach(function (r) {
        rows.push([code, r.d, num(r.p), num(r.y), num(r.pb), num(r.pe), num(r.nd), num(r.po), num(r.cv), num(r.dc)]);
      });
    });
    download("hk_history_" + stamp() + ".csv", rows);
  }

  function build() {
    if (document.getElementById("wing-export")) return;
    var wrap = document.createElement("div");
    wrap.id = "wing-export";
    wrap.style.cssText = "position:fixed;left:14px;bottom:14px;z-index:9999;font-family:inherit;";
    var menu = document.createElement("div");
    menu.style.cssText = "display:none;margin-bottom:8px;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:6px;box-shadow:0 2px 10px rgba(0,0,0,.5);";
    var btn = document.createElement("button");
    btn.textContent = "匯出 CSV ▾";
    btn.style.cssText = "background:#0f172a;color:#f1f5f9;border:1px solid #60a5fa;border-radius:999px;padding:9px 16px;font-size:14px;font-weight:700;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.4);";

    function item(label, fn) {
      var b = document.createElement("button");
      b.textContent = label;
      b.style.cssText = "display:block;width:100%;text-align:left;background:transparent;color:#f1f5f9;border:0;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer;white-space:nowrap;";
      b.onmouseenter = function () { b.style.background = "rgba(59,130,246,.18)"; };
      b.onmouseleave = function () { b.style.background = "transparent"; };
      b.onclick = async function () {
        menu.style.display = "none";
        var old = btn.textContent;
        btn.textContent = "匯出中...";
        try { await fn(); } catch (e) { alert("匯出失敗：" + e.message); }
        btn.textContent = old;
      };
      menu.appendChild(b);
    }
    item("合併總表（每隻股票一行）", exportSummary);
    item("事件與新聞（除淨、業績、新聞）", exportEvents);
    item("每日歷史（趨勢）", exportHistory);

    btn.onclick = function () { menu.style.display = menu.style.display === "none" ? "block" : "none"; };
    document.addEventListener("click", function (e) { if (!wrap.contains(e.target)) menu.style.display = "none"; });
    wrap.appendChild(menu);
    wrap.appendChild(btn);
    document.body.appendChild(wrap);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
