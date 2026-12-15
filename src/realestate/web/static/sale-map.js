// Próba rabatu z mapy (WEB-15, CALC-09): oferty sprzedaży wokół nieruchomości, dodawanie
// do próby i usuwanie z niej przez /api/v1 (comparables); po zmianie — świeże dane mapy.
(function () {
  "use strict";
  var dataEl = document.getElementById("map-data");
  if (!dataEl || !window.REMap) return;
  var M = window.REMap, el = M.el, fmt = M.fmt;
  var data = JSON.parse(dataEl.textContent);
  var pid = data.property.id;
  var COLORS = { sample: "#3fb950", excluded: "#f85149", candidate: "#58a6ff", other: "#8b949e" };
  var LABELS = { sample: "w próbie", excluded: "usunięta z próby", candidate: "poza próbą", other: "inny rynek" };
  var MARKETS = { primary: "pierwotny", secondary: "wtórny" };
  var sameMarket = document.getElementById("same-market");

  var ctx = M.create(data, { poiStatus: document.getElementById("poi-status") });
  var map = ctx.map;
  var markers = L.layerGroup().addTo(map);
  // stałe etykiety cen tylko po przybliżeniu — przy całej próbie nachodzą na siebie
  var LABEL_ZOOM = 15, labelsOn = map.getZoom() >= LABEL_ZOOM;
  map.on("zoomend", function () {
    var on = map.getZoom() >= LABEL_ZOOM;
    if (on !== labelsOn) { labelsOn = on; renderMarkers(); }
  });

  function k(v) { return v === null || v === undefined ? "—" : (v / 1000).toFixed(1).replace(".", ","); }

  function action(x) {
    if (x.state === "sample") return ["exclude", "Usuń z próby"];
    if (x.state === "excluded") return ["restore", "Przywróć do próby"];
    return ["add", "Dodaj do próby"];
  }

  function popup(x) {
    var box = el("div");
    box.appendChild(el("strong", fmt(x.price_m2, " zł/m²")));
    box.appendChild(el("div", fmt(x.price, " zł") + " · " + M.num(x.area_m2) + " m² · rynek " +
      (MARKETS[x.market] || x.market)));
    box.appendChild(el("div", x.address + (x.district ? ", " + x.district : "")));
    box.appendChild(el("div", fmt(x.distance_m, " m") + " · " + LABELS[x.state] + (x.manual ? " · ręczna" : "")));
    box.appendChild(el("a", "szczegóły #" + x.id, { href: "/properties/" + x.id }));
    if (x.url) {
      box.appendChild(document.createTextNode(" · "));
      box.appendChild(el("a", "ogłoszenie ↗", { href: x.url, target: "_blank", rel: "noopener noreferrer" }));
    }
    box.appendChild(el("br"));
    var a = action(x);
    var b = el("button", a[1], { type: "button" });
    b.addEventListener("click", function () { act(a[0], x.id); });
    box.appendChild(b);
    return box;
  }

  function visible(x) {
    return !sameMarket || !sameMarket.checked || x.state !== "other";
  }

  function renderMarkers() {
    markers.clearLayers();
    data.offers.forEach(function (x) {
      if (!visible(x)) return;
      var m = L.circleMarker([x.lat, x.lon], {
        radius: x.state === "sample" ? 7 : 5, color: "#0d1117", weight: 1,
        fillColor: COLORS[x.state], fillOpacity: 0.9,
      });
      m.bindTooltip(k(x.price_m2) + " tys.", {
        permanent: x.state === "sample" && map.getZoom() >= LABEL_ZOOM, direction: "top",
        className: "price-tip", offset: [0, -4],
      });
      m.bindPopup(function () { return popup(x); });
      m.on("click", function () { highlight(x.id); });
      m.offerId = x.id;
      markers.addLayer(m);
    });
  }

  var tbody = document.querySelector("#sale-table tbody");

  function row(x) {
    var tr = el("tr", null, { "data-id": x.id, class: "st-row-" + (x.state === "sample" ? "compared" : x.state) });
    var td = el("td");
    td.appendChild(el("a", x.address, { href: "/properties/" + x.id }));
    if (x.district) { td.appendChild(el("br")); td.appendChild(el("small", x.district)); }
    tr.appendChild(td);
    tr.appendChild(el("td", MARKETS[x.market] || x.market));
    tr.appendChild(el("td", M.num(x.area_m2), { class: "n" }));
    tr.appendChild(el("td", fmt(x.price), { class: "n" }));
    tr.appendChild(el("td", fmt(x.price_m2), { class: "n" }));
    tr.appendChild(el("td", fmt(x.distance_m, " m"), { class: "n" }));
    td = el("td");
    td.appendChild(el("span", null, { class: "dot", style: "background:" + COLORS[x.state] }));
    td.appendChild(document.createTextNode(" " + LABELS[x.state] + (x.manual ? " · ręczna" : "")));
    tr.appendChild(td);
    td = el("td");
    var a = action(x);
    var b = el("button", a[1], { type: "button" });
    b.addEventListener("click", function () { act(a[0], x.id); });
    td.appendChild(b);
    tr.appendChild(td);
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("a, button, input")) return;
      map.setView([x.lat, x.lon], Math.max(map.getZoom(), 16));
      markers.eachLayer(function (m) { if (m.offerId === x.id) m.openPopup(); });
      highlight(x.id);
    });
    return tr;
  }

  function renderTable() {
    tbody.textContent = "";
    data.offers.forEach(function (x) {
      var tr = row(x);
      if (!visible(x)) tr.classList.add("hidden");
      tbody.appendChild(tr);
    });
  }

  function renderSummary() {
    Object.keys(data.counts).forEach(function (key) {
      var s = document.querySelector('[data-c="' + key + '"]');
      if (s) s.textContent = data.counts[key];
    });
    var a = data.analysis || {};
    var set = function (key, v) { var s = document.querySelector('[data-k="' + key + '"]'); if (s) s.textContent = v; };
    set("price_m2", fmt(a.price_m2));
    set("offers_median_m2", fmt(a.offers_median_m2));
    set("offers_sample_size", a.offers_sample_size || 0);
    set("discount_vs_offers_pct", a.discount_vs_offers_pct === null || a.discount_vs_offers_pct === undefined
      ? "—" : a.discount_vs_offers_pct.toFixed(2).replace(".", ",") + " %");
  }

  // Bez przewijania strony przy wyborze punktu (WEB-12).
  function highlight(id) {
    document.querySelectorAll("#sale-table tr.focus").forEach(function (t) { t.classList.remove("focus"); });
    var tr = document.querySelector('#sale-table tr[data-id="' + id + '"]');
    if (tr) tr.classList.add("focus");
  }

  function render() {
    M.keepScroll(function () { renderMarkers(); renderTable(); renderSummary(); });
  }

  function act(kind, id) {
    var base = "/api/v1/properties/" + pid + "/comparables";
    var req = kind === "add"
      ? M.api(base, M.jsonBody("POST", { ref: String(id) }))
      : M.api(base + "/" + id, M.jsonBody("PATCH", { excluded: kind === "exclude" }));
    req.then(function () { return M.api("/api/v1/properties/" + pid + "/sale-map"); })
      .then(function (j) { data = j; map.closePopup(); render(); })
      .catch(function (e) { alert("Nie udało się: " + e.message); });
  }

  if (sameMarket) sameMarket.addEventListener("change", render);
  render();
})();
