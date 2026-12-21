(function () {
  var css = [
    "@media (min-width:700px){",
    ".wing-wide{max-width:1800px !important;width:100% !important;}",
    ".wing-grid{display:grid !important;grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:12px !important;align-items:start !important;}",
    ".wing-grid > *{margin:0 !important;min-width:0 !important;}",
    ".wing-grid.wing-masonry{display:flex !important;gap:12px !important;align-items:flex-start !important;}",
    ".wing-col{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:12px;}",
    ".wing-col > *{margin:0 !important;min-width:0 !important;}",
    "}",
    "@media (min-width:1100px){.wing-grid:not(.wing-masonry){grid-template-columns:repeat(3,minmax(0,1fr)) !important;}}",
    "@media (min-width:1500px){.wing-grid:not(.wing-masonry){grid-template-columns:repeat(4,minmax(0,1fr)) !important;}}"
  ].join("\n");
  var st = document.createElement("style");
  st.textContent = css;
  document.head.appendChild(st);

  function colCount() {
    var w = window.innerWidth;
    return w >= 1500 ? 4 : (w >= 1100 ? 3 : (w >= 700 ? 2 : 1));
  }

  function findGrid() {
    var existing = document.querySelector(".wing-grid");
    if (existing) return existing;
    var card = document.querySelector("article.card") || document.querySelector(".card");
    if (!card || !card.parentElement || card.parentElement === document.body) return null;
    return card.parentElement;
  }

  function flatten(p) {
    var cols = [].slice.call(p.children).filter(function (c) { return c.classList.contains("wing-col"); });
    if (!cols.length) return;
    var all = [];
    cols.forEach(function (col) { [].slice.call(col.children).forEach(function (c) { all.push(c); }); });
    all.sort(function (a, b) { return Number(a.getAttribute("data-widx")) - Number(b.getAttribute("data-widx")); });
    all.forEach(function (c) { p.appendChild(c); });
    cols.forEach(function (col) { if (col.parentElement) col.parentElement.removeChild(col); });
  }

  function apply() {
    var p = findGrid();
    if (!p) return;
    if (!p.classList.contains("wing-grid")) p.classList.add("wing-grid");
    var a = p.parentElement;
    while (a && a !== document.body && a !== document.documentElement) {
      if (!a.classList.contains("wing-wide")) a.classList.add("wing-wide");
      a = a.parentElement;
    }

    var n = colCount();
    var cols = [].slice.call(p.children).filter(function (c) { return c.classList.contains("wing-col"); });
    var fresh = [].slice.call(p.children).filter(function (c) { return !c.classList.contains("wing-col"); });

    if (n < 2) {
      flatten(p);
      p.classList.remove("wing-masonry");
      return;
    }
    if (fresh.length === 0 && cols.length === n) return;
    if (fresh.length === 0 && cols.length === 0) return;

    var all = [];
    if (cols.length && fresh.length === 0) {
      cols.forEach(function (col) { [].slice.call(col.children).forEach(function (c) { all.push(c); }); });
      all.sort(function (x, y) { return Number(x.getAttribute("data-widx")) - Number(y.getAttribute("data-widx")); });
      cols.forEach(function (col) { p.removeChild(col); });
    } else {
      cols.forEach(function (col) { p.removeChild(col); });
      all = fresh;
      all.forEach(function (c, i) { c.setAttribute("data-widx", String(i)); });
    }
    if (all.length < 2) {
      all.forEach(function (c) { p.appendChild(c); });
      p.classList.remove("wing-masonry");
      return;
    }

    p.classList.add("wing-masonry");
    var newCols = [];
    for (var i = 0; i < n; i++) {
      var d = document.createElement("div");
      d.className = "wing-col";
      p.appendChild(d);
      newCols.push(d);
    }
    all.forEach(function (c) { newCols[0].appendChild(c); });
    var hs = all.map(function (c) { return c.offsetHeight; });
    all.forEach(function (c) { newCols[0].removeChild(c); });
    var tot = [];
    for (var t = 0; t < n; t++) tot.push(0);
    all.forEach(function (c, idx) {
      var k = tot.indexOf(Math.min.apply(null, tot));
      newCols[k].appendChild(c);
      tot[k] += hs[idx] + 12;
    });
  }

  var timer = null;
  function schedule() {
    if (timer) return;
    timer = setTimeout(function () { timer = null; apply(); }, 50);
  }

  function start() {
    apply();
    var obs = new MutationObserver(schedule);
    obs.observe(document.body, { childList: true, subtree: true });
    var rt = null;
    window.addEventListener("resize", function () {
      clearTimeout(rt);
      rt = setTimeout(apply, 200);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
