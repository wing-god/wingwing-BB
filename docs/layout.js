(function () {
  var css = [
    "@media (min-width:700px){",
    ".wing-wide{max-width:1800px !important;width:100% !important;}",
    ".wing-grid{display:grid !important;grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:12px !important;align-items:start !important;}",
    ".wing-grid > *{margin:0 !important;min-width:0 !important;}",
    "}",
    "@media (min-width:1100px){.wing-grid{grid-template-columns:repeat(3,minmax(0,1fr)) !important;}}",
    "@media (min-width:1500px){.wing-grid{grid-template-columns:repeat(4,minmax(0,1fr)) !important;}}"
  ].join("\n");
  var st = document.createElement("style");
  st.textContent = css;
  document.head.appendChild(st);

  function apply() {
    var card = document.querySelector("article.card") || document.querySelector(".card");
    if (!card || !card.parentElement || card.parentElement === document.body) return;
    var p = card.parentElement;
    if (!p.classList.contains("wing-grid")) p.classList.add("wing-grid");
    var a = p.parentElement;
    while (a && a !== document.body && a !== document.documentElement) {
      if (!a.classList.contains("wing-wide")) a.classList.add("wing-wide");
      a = a.parentElement;
    }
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
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
