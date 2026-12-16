// Próba transakcji RCN z mapy (RCN-05). Dane: #map-data; transakcje zgrupowane w budynki
// (ten sam punkt). Zmiany przez /api/v1/properties/{id}/rcn — potem świeże dane mapy.
(function () {
  "use strict";
  var dataEl = document.getElementById("map-data");
  if (!dataEl || !window.REMap) return;
  var M = window.REMap, el = M.el, fmt = M.fmt;
  var data = JSON.parse(dataEl.textContent);
  var pid = data.property.id;
  var ORDER = { sample: 0, excluded: 1, fits: 2, other: 3 };
  var COLORS = { sample: "#3fb950", excluded: "#f85149", fits: "#58a6ff", other: "#8b949e" };
  var LABELS = { sample: "w próbie", excluded: "wykluczona", fits: "pasuje (poza próbą)", other: "nie pasuje" };
  var ROW_CLASS = { sample: "compared", excluded: "excluded", fits: "fits", other: "other" };
  var MARKETS = { primary: "pierwotny", secondary: "wtórny" };
  var MAX_ROWS = 300, MAX_POPUP = 25;
  var onlyFits = document.getElementById("only-fits");

  var ctx = M.create(data, { poiStatus: document.getElementById("poi-status") });
  var map = ctx.map;
  var markers = L.layerGroup().addTo(map);

  function k(v) { return v === null || v === undefined ? "—" : (v / 1000).toFixed(1).replace(".", ","); }
  function pct(v) { return v === null || v === undefined ? "—" : v.toFixed(2).replace(".", ",") + " %"; }

  function visible(x) { return !onlyFits || !onlyFits.checked || x.state !== "other"; }

  function action(x) {
    if (x.state === "sample") return ["remove", "Usuń z próby"];
    if (x.state === "excluded") return ["restore", "Przywróć"];
    return ["add", "Dodaj do próby"];
  }

  function button(x, short) {
    var a = action(x);
    var b = el("button", short && a[0] === "add" ? "Dodaj" : a[1], { type: "button" });
    b.addEventListener("click", function () { act(a[0], [x.rcn_id]); });
    return b;
  }

  function describe(x) {
    return (x.deed_date || "—") + " · " + M.num(x.area_m2) + " m² · " + fmt(x.unit_price_m2, " zł/m²") +
      " · " + (MARKETS[x.market] || "rynek ?") + " · " + LABELS[x.state] + (x.manual ? " (ręczna)" : "") +
      (x.reason ? " — " + x.reason : "") + (x.is_new ? " · nowa" : "");
  }

  // --- budynki ------------------------------------------------------------------------
  function buildings() {
    var groups = {};
    data.transactions.forEach(function (x) {
      if (!visible(x)) return;
      var key = x.lat.toFixed(6) + "," + x.lon.toFixed(6);
      (groups[key] = groups[key] || []).push(x);
    });
    return Object.keys(groups).map(function (key) {
      var items = groups[key].sort(function (a, b) { return ORDER[a.state] - ORDER[b.state]; });
      return { lat: items[0].lat, lon: items[0].lon, items: items, state: items[0].state };
    });
  }

  function popup(b) {
    var box = el("div", null, { class: "rcn-popup" });
    box.appendChild(el("strong", b.items[0].address));
    box.appendChild(el("div", b.items.length + " transakcji · " + fmt(b.items[0].distance_m, " m")));
    var list = el("ul");
    b.items.slice(0, MAX_POPUP).forEach(function (x) {
      var li = el("li", describe(x) + " ");
      li.appendChild(button(x, true));
      list.appendChild(li);
    });
    box.appendChild(list);
    if (b.items.length > MAX_POPUP) box.appendChild(el("div", "… i " + (b.items.length - MAX_POPUP) + " więcej (tabela)"));
    return box;
  }

  function renderMarkers() {
    markers.clearLayers();
    buildings().forEach(function (b) {
      var inSample = b.items.filter(function (x) { return x.state === "sample"; }).length;
      var m = L.circleMarker([b.lat, b.lon], {
        radius: inSample ? 7 : 5, color: "#0d1117", weight: 1, fillColor: COLORS[b.state], fillOpacity: 0.9,
      });
      var prices = b.items.map(function (x) { return x.unit_price_m2; }).sort(function (a, c) { return a - c; });
      m.bindTooltip(b.items.length + " × " + k(prices[Math.floor((prices.length - 1) / 2)]) + " tys. zł/m²",
        { direction: "top", className: "price-tip", offset: [0, -4] });
      m.bindPopup(function () { return popup(b); }, { maxWidth: 420 });
      m.on("click", function () { highlight(b.items[0].rcn_id); });
      m.rcnIds = b.items.map(function (x) { return x.rcn_id; });
      markers.addLayer(m);
    });
  }

  // --- tabela -------------------------------------------------------------------------
  var tbody = document.querySelector("#rcn-table tbody");
  var note = document.getElementById("table-note");

  function row(x) {
    var tr = el("tr", null, { "data-id": x.rcn_id, class: "st-row-" + ROW_CLASS[x.state] });
    var td = el("td");
    if (x.state !== "sample") {
      td.appendChild(el("input", null, { type: "checkbox", name: "rcn_ids", value: x.rcn_id,
        form: "link-form", "aria-label": "Zaznacz transakcję" }));
    }
    tr.appendChild(td);
    td = el("td", x.deed_date || "—", { class: "nowrap" });
    if (x.is_new) { td.appendChild(document.createTextNode(" ")); td.appendChild(el("span", "nowa", { class: "flag flag-new" })); }
    tr.appendChild(td);
    tr.appendChild(el("td", x.address));
    tr.appendChild(el("td", MARKETS[x.market] || "—"));
    tr.appendChild(el("td", M.num(x.area_m2), { class: "n" }));
    tr.appendChild(el("td", fmt(x.price), { class: "n" }));
    tr.appendChild(el("td", fmt(x.unit_price_m2), { class: "n" }));
    tr.appendChild(el("td", fmt(x.distance_m, " m"), { class: "n" }));
    td = el("td");
    td.appendChild(el("span", null, { class: "dot st-" + ROW_CLASS[x.state] }));
    td.appendChild(document.createTextNode(" " + LABELS[x.state] + (x.manual ? " · ręczna" : "") +
      (x.reason ? " — " + x.reason : "")));
    tr.appendChild(td);
    td = el("td");
    td.appendChild(button(x, true));
    tr.appendChild(td);
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("a, button, input")) return;
      focusOn(x);
    });
    return tr;
  }

  function renderTable() {
    tbody.textContent = "";
    var shown = data.transactions.filter(visible);
    shown.slice(0, MAX_ROWS).forEach(function (x) { tbody.appendChild(row(x)); });
    if (!shown.length) {
      var tr = el("tr");
      tr.appendChild(el("td", "Brak transakcji w promieniu " + fmt(data.max_radius_m, " m") + ".", { colspan: 10 }));
      tbody.appendChild(tr);
    }
    note.textContent = shown.length > MAX_ROWS
      ? "Tabela: pierwsze " + MAX_ROWS + " z " + shown.length + " (najpierw próba, potem najbliższe)." : "";
  }

  function renderSummary() {
    Object.keys(data.counts).forEach(function (key) {
      var s = document.querySelector('[data-c="' + key + '"]');
      if (s) s.textContent = data.counts[key];
    });
    var a = data.analysis || {};
    var set = function (key, v) { var s = document.querySelector('[data-k="' + key + '"]'); if (s) s.textContent = v; };
    set("price_m2", fmt(a.price_m2));
    set("rcn_median_m2", fmt(a.rcn_median_m2));
    set("rcn_sample_size", a.rcn_sample_size === null || a.rcn_sample_size === undefined ? "—" : a.rcn_sample_size);
    set("rcn_radius_m", fmt(a.rcn_radius_m));
    set("discount_vs_rcn_pct", pct(a.discount_vs_rcn_pct));
  }

  function highlight(id) {
    document.querySelectorAll("#rcn-table tr.focus").forEach(function (t) { t.classList.remove("focus"); });
    var tr = document.querySelector('#rcn-table tr[data-id="' + CSS.escape(id) + '"]');
    if (tr) tr.classList.add("focus");
  }

  function focusOn(x) {
    map.setView([x.lat, x.lon], Math.max(map.getZoom(), 16));
    markers.eachLayer(function (m) { if (m.rcnIds.indexOf(x.rcn_id) >= 0) m.openPopup(); });
    highlight(x.rcn_id);
  }

  function render() {
    M.keepScroll(function () { renderMarkers(); renderTable(); renderSummary(); });
  }

  // --- akcje przez API ----------------------------------------------------------------
  function act(kind, ids) {
    if (!ids.length) return;
    var base = "/api/v1/properties/" + pid + "/rcn";
    var one = base + "/" + encodeURIComponent(ids[0]);
    var req;
    if (kind === "add") req = M.api(base, M.jsonBody("POST", { rcn_ids: ids }));
    else if (kind === "restore") req = M.api(one, M.jsonBody("PATCH", { excluded: false }));
    else req = M.api(one, { method: "DELETE" });
    req.then(function () { return M.api("/api/v1/properties/" + pid + "/rcn-map"); })
      .then(function (j) { data = j; map.closePopup(); render(); })
      .catch(function (e) { alert("Nie udało się: " + e.message); });
  }

  document.getElementById("link-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var ids = Array.prototype.map.call(
      document.querySelectorAll('input[name="rcn_ids"][form="link-form"]:checked'),
      function (c) { return c.value; });
    act("add", ids);
  });
  if (onlyFits) onlyFits.addEventListener("change", render);
  render();
})();
