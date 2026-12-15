// Mapa ofert najmu wokół nieruchomości (WEB-12). Dane: #map-data (JSON z serwera),
// zmiany przez /api/v1 — po każdej mapa i tabela są odświeżane z odpowiedzi.
(function () {
  "use strict";
  var dataEl = document.getElementById("map-data");
  if (!dataEl || !window.L) return;
  var data = JSON.parse(dataEl.textContent);
  var pid = data.property.id;
  var COLORS = { compared: "#3fb950", excluded: "#f85149", fits: "#58a6ff", other: "#8b949e" };
  var LABELS = { compared: "w porównaniu", excluded: "wykluczona", fits: "pasuje", other: "nie pasuje" };
  var onlyFits = document.getElementById("only-fits");

  function fmt(v, unit) {
    if (v === null || v === undefined) return "—";
    return Math.round(v).toLocaleString("pl-PL") + (unit || "");
  }

  function el(tag, text, attrs) {
    var e = document.createElement(tag);
    if (text !== undefined && text !== null) e.textContent = text;
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    return e;
  }

  // --- mapa ---------------------------------------------------------------------------
  var center = [data.property.lat, data.property.lon];
  var transport = L.tileLayer("https://tile.memomaps.de/tilegen/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: 'Mapa: <a href="https://memomaps.de/">memomaps.de</a> CC-BY-SA, dane &copy; ' +
      '<a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  });
  var osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  });
  var map = L.map("map", { layers: [transport], preferCanvas: true, zoomSnap: 0.25 });
  L.control.layers({ "Komunikacja miejska (ÖPNVKarte)": transport, "OpenStreetMap": osm }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  map.fitBounds(L.latLng(center).toBounds(2 * data.max_radius_m), { padding: [10, 10] });

  function ring(radius, opts, label) {
    L.circle(center, Object.assign({ radius: radius, fill: false, weight: 1.5 }, opts)).addTo(map);
    var north = [center[0] + radius / 111320, center[1]];
    L.marker(north, {
      interactive: false,
      icon: L.divIcon({ className: "ring-label", html: label, iconSize: null, iconAnchor: [12, 14] }),
    }).addTo(map);
  }
  data.rings_m.forEach(function (r) {
    ring(r, { color: "#1f6feb", dashArray: "4 6" }, r / 1000 + " km");
  });
  ring(data.max_radius_m, { color: "#d1242f", dashArray: "8 6", weight: 2 },
       (data.max_radius_m / 1000).toLocaleString("pl-PL") + " km (maks.)");

  L.marker(center, { zIndexOffset: 1000, title: data.property.address })
    .addTo(map)
    .bindPopup(el("strong", data.property.address));

  var markers = L.layerGroup().addTo(map);

  function popup(x) {
    var box = el("div");
    box.appendChild(el("strong", fmt(x.rent, " zł") + " / mies."));
    box.appendChild(el("div", "czynsz " + fmt(x.admin_fee, " zł") + " · " +
      (x.area_m2 === null ? "—" : x.area_m2.toLocaleString("pl-PL")) + " m² · " +
      (x.rooms || "—") + " pok."));
    box.appendChild(el("div", (x.street || "—") + (x.district ? ", " + x.district : "")));
    box.appendChild(el("div", fmt(x.distance_m, " m") + " · " + LABELS[x.state] +
      (x.manual ? " · ręczna" : "")));
    var a = el("a", "oferta " + x.portal_id + " ↗", { href: x.url, target: "_blank", rel: "noopener noreferrer" });
    box.appendChild(a);
    box.appendChild(el("br"));
    var compared = x.state === "compared";
    var b = el("button", compared ? "Usuń z porównania" : "Dodaj do porównania", { type: "button" });
    b.addEventListener("click", function () { act(compared ? "unlink" : "link", [x.id]); });
    box.appendChild(b);
    return box;
  }

  function visible(x) {
    return !onlyFits || !onlyFits.checked || x.state !== "other";
  }

  function renderMarkers() {
    markers.clearLayers();
    data.rentals.forEach(function (x) {
      if (!visible(x)) return;
      var m = L.circleMarker([x.lat, x.lon], {
        radius: x.state === "compared" ? 7 : 5, color: "#0d1117", weight: 1,
        fillColor: COLORS[x.state], fillOpacity: 0.9,
      });
      m.bindPopup(function () { return popup(x); });
      m.on("click", function () { highlight(x.id); });
      m.rentalId = x.id;
      markers.addLayer(m);
    });
  }

  // --- tabela -------------------------------------------------------------------------
  var tbody = document.querySelector("#rental-table tbody");

  function row(x) {
    var tr = el("tr", null, { "data-id": x.id, class: "st-row-" + x.state });
    var td = el("td");
    if (x.state !== "compared") {
      td.appendChild(el("input", null, { type: "checkbox", name: "rental_ids", value: x.id,
        form: "link-form", "aria-label": "Zaznacz ofertę " + x.portal_id }));
    }
    tr.appendChild(td);
    td = el("td");
    td.appendChild(el("a", x.portal_id + " ↗", { href: x.url, target: "_blank", rel: "noopener noreferrer" }));
    tr.appendChild(td);
    td = el("td", x.street || "—");
    if (x.district) { td.appendChild(el("br")); td.appendChild(el("small", x.district)); }
    tr.appendChild(td);
    tr.appendChild(el("td", fmt(x.rent), { class: "n" }));
    tr.appendChild(el("td", fmt(x.admin_fee), { class: "n" }));
    tr.appendChild(el("td", x.area_m2 === null ? "—" : x.area_m2.toLocaleString("pl-PL"), { class: "n" }));
    tr.appendChild(el("td", x.rooms || "—", { class: "n" }));
    tr.appendChild(el("td", fmt(x.distance_m, " m"), { class: "n" }));
    td = el("td");
    td.appendChild(el("span", null, { class: "dot st-" + x.state }));
    td.appendChild(document.createTextNode(" " + LABELS[x.state] + (x.manual ? " · ręczna" : "")));
    tr.appendChild(td);
    td = el("td");
    var compared = x.state === "compared";
    var b = el("button", compared ? "Usuń z porównania" : "Dodaj", { type: "button" });
    b.addEventListener("click", function () { act(compared ? "unlink" : "link", [x.id]); });
    td.appendChild(b);
    tr.appendChild(td);
    tr.addEventListener("click", function (ev) {
      if (ev.target.closest("a, button, input")) return;
      focusOn(x);
    });
    return tr;
  }

  function renderTable() {
    tbody.textContent = "";
    data.rentals.forEach(function (x) {
      var tr = row(x);
      if (!visible(x)) tr.classList.add("hidden");
      tbody.appendChild(tr);
    });
  }

  function renderSummary() {
    Object.keys(data.counts).forEach(function (k) {
      var s = document.querySelector('[data-c="' + k + '"]');
      if (s) s.textContent = data.counts[k];
    });
    var a = data.analysis || {};
    var set = function (k, v) { var s = document.querySelector('[data-k="' + k + '"]'); if (s) s.textContent = v; };
    set("monthly_rent", fmt(a.monthly_rent));
    set("rent_sample_size", a.rent_sample_size === undefined ? "—" : a.rent_sample_size);
    set("roi_pct", a.roi_pct === null || a.roi_pct === undefined ? "—"
      : a.roi_pct.toFixed(2).replace(".", ",") + " %");
  }

  function highlight(id) {
    document.querySelectorAll("#rental-table tr.focus").forEach(function (t) { t.classList.remove("focus"); });
    var tr = document.querySelector('#rental-table tr[data-id="' + id + '"]');
    if (tr) { tr.classList.add("focus"); tr.scrollIntoView({ block: "nearest" }); }
  }

  function focusOn(x) {
    map.setView([x.lat, x.lon], Math.max(map.getZoom(), 16));
    markers.eachLayer(function (m) { if (m.rentalId === x.id) m.openPopup(); });
    highlight(x.id);
  }

  function render() { renderMarkers(); renderTable(); renderSummary(); }

  // --- akcje przez API ----------------------------------------------------------------
  function act(kind, ids) {
    if (!ids.length) return;
    var url = "/api/v1/properties/" + pid + "/rentals/" + (kind === "link" ? "link" : ids[0]);
    var opts = kind === "link"
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rental_ids: ids }) }
      : { method: "DELETE" };
    fetch(url, opts)
      .then(function (r) {
        return r.json().then(function (j) {
          if (!r.ok) throw new Error(j.detail || r.statusText);
          return j;
        });
      })
      .then(function (j) { data = j; map.closePopup(); render(); })
      .catch(function (e) { alert("Nie udało się: " + e.message); });
  }

  document.getElementById("link-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var ids = Array.prototype.map.call(
      document.querySelectorAll('input[name="rental_ids"][form="link-form"]:checked'),
      function (c) { return Number(c.value); });
    act("link", ids);
  });
  if (onlyFits) onlyFits.addEventListener("change", render);
  render();
})();
