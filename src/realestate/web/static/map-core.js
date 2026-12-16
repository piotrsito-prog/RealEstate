// Wspólny rdzeń map (WEB-12, WEB-14, WEB-15): kafelki, okręgi, znacznik mieszkania,
// punkty okolicy z Overpass API (komunikacja, sklepy, usługi), pomocnicze funkcje.
// Kafelki i punkty pobiera przeglądarka (decyzja 0009) — serwer aplikacji nie łączy się z nimi.
(function () {
  "use strict";
  if (!window.L) return;

  function fmt(v, unit) {
    if (v === null || v === undefined) return "—";
    return Math.round(v).toLocaleString("pl-PL") + (unit || "");
  }

  function num(v, digits) {
    if (v === null || v === undefined) return "—";
    return v.toLocaleString("pl-PL", { maximumFractionDigits: digits === undefined ? 1 : digits });
  }

  function el(tag, text, attrs) {
    var e = document.createElement(tag);
    if (text !== undefined && text !== null) e.textContent = text;
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    return e;
  }

  function api(url, opts) {
    return fetch(url, opts).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.detail || r.statusText);
        return j;
      });
    });
  }

  function jsonBody(method, body) {
    return { method: method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  }

  // Zachowaj pozycję przewinięcia strony przy odświeżaniu tabeli (WEB-12: wybór punktu
  // nie przewija strony — widok zostaje na mapie).
  function keepScroll(fn) {
    var x = window.scrollX, y = window.scrollY;
    fn();
    window.scrollTo(x, y);
  }

  // --- mapa ---------------------------------------------------------------------------
  function create(data, opts) {
    opts = opts || {};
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
    var control = L.control.layers({ "Komunikacja miejska (ÖPNVKarte)": transport, "OpenStreetMap": osm })
      .addTo(map);
    L.control.scale({ imperial: false }).addTo(map);
    var span = data.max_radius_m || (data.rings_m && data.rings_m[data.rings_m.length - 1]) || 1000;
    map.fitBounds(L.latLng(center).toBounds(2 * span), { padding: [10, 10] });

    function ring(radius, style, label) {
      L.circle(center, Object.assign({ radius: radius, fill: false, weight: 1.5, interactive: false }, style))
        .addTo(map);
      L.marker([center[0] + radius / 111320, center[1]], {
        interactive: false,
        icon: L.divIcon({ className: "ring-label", html: label, iconSize: null, iconAnchor: [12, 14] }),
      }).addTo(map);
    }
    function km(r) { return (r / 1000).toLocaleString("pl-PL") + " km"; }
    (data.rings_m || []).forEach(function (r) {
      ring(r, { color: "#1f6feb", dashArray: "4 6" }, r < 1000 ? r + " m" : km(r));
    });
    if (data.max_radius_m) {
      ring(data.max_radius_m, { color: "#d1242f", dashArray: "8 6", weight: 2 }, km(data.max_radius_m) + " (maks.)");
    }
    var marker = L.marker(center, { zIndexOffset: 1000, title: data.property.address })
      .addTo(map)
      .bindPopup(el("strong", data.property.address));

    var ctx = { map: map, center: center, control: control, marker: marker };
    if (data.poi_radius_m) {
      ctx.poi = poi(ctx, data.poi_radius_m, !!opts.poiOn, opts.poiStatus);
    }
    return ctx;
  }

  // --- punkty okolicy (Overpass) ------------------------------------------------------
  var POI = {
    transport: { label: "Przystanki", color: "#a371f7" },
    shop: { label: "Sklepy", color: "#e3b341" },
    service: { label: "Usługi", color: "#db61a2" },
  };
  var NAMES = {
    bus_stop: "przystanek autobusowy", tram_stop: "przystanek tramwajowy", station: "stacja",
    subway_entrance: "wejście do metra", halt: "przystanek kolejowy", platform: "peron",
    supermarket: "supermarket", convenience: "sklep spożywczy", bakery: "piekarnia",
    butcher: "mięsny", greengrocer: "warzywniak", mall: "centrum handlowe", chemist: "drogeria",
    kiosk: "kiosk", clothes: "odzież", hairdresser: "fryzjer", beauty: "salon urody",
    pharmacy: "apteka", post_office: "poczta", bank: "bank", atm: "bankomat", clinic: "przychodnia",
    doctors: "lekarz", dentist: "dentysta", hospital: "szpital", restaurant: "restauracja",
    cafe: "kawiarnia", fast_food: "bar", kindergarten: "przedszkole", school: "szkoła",
    library: "biblioteka", fuel: "stacja paliw", parcel_locker: "paczkomat",
  };
  var SERVICE_SHOPS = { hairdresser: 1, beauty: 1, laundry: 1, dry_cleaning: 1, optician: 1 };

  function query(c, r) {
    var a = "(around:" + Math.round(r) + "," + c[0].toFixed(6) + "," + c[1].toFixed(6) + ")";
    return "[out:json][timeout:25];(" +
      "node" + a + "[highway=bus_stop];" +
      "node" + a + "[railway~\"^(tram_stop|station|halt|subway_entrance)$\"];" +
      "node" + a + "[public_transport=station];" +
      "nwr" + a + "[shop];" +
      "nwr" + a + "[amenity~\"^(pharmacy|post_office|bank|atm|clinic|doctors|dentist|hospital|" +
      "restaurant|cafe|fast_food|kindergarten|school|library|fuel|parcel_locker)$\"];" +
      ");out center tags;";
  }

  function classify(t) {
    if (t.highway === "bus_stop" || t.railway || t.public_transport === "station") {
      return ["transport", NAMES[t.highway] || NAMES[t.railway] || "stacja"];
    }
    if (t.shop) {
      return [SERVICE_SHOPS[t.shop] ? "service" : "shop", NAMES[t.shop] || "sklep (" + t.shop + ")"];
    }
    if (t.amenity) return ["service", NAMES[t.amenity] || t.amenity];
    return null;
  }

  function poi(ctx, radius, on, statusEl) {
    var groups = {}, loaded = false, loading = false;
    Object.keys(POI).forEach(function (k) {
      groups[k] = L.layerGroup();
      ctx.control.addOverlay(groups[k], '<span class="dot" style="background:' + POI[k].color + '"></span> ' +
        POI[k].label + " (" + radius + " m)");
      if (on) groups[k].addTo(ctx.map);
    });
    function status(t) { if (statusEl) statusEl.textContent = t; }

    function draw(items) {
      var counts = { transport: 0, shop: 0, service: 0 };
      items.forEach(function (e) {
        var lat = e.lat !== undefined ? e.lat : e.center && e.center.lat;
        var lon = e.lon !== undefined ? e.lon : e.center && e.center.lon;
        var c = classify(e.tags || {});
        if (lat === undefined || !c) return;
        counts[c[0]] += 1;
        var box = el("div");
        box.appendChild(el("strong", (e.tags && e.tags.name) || c[1]));
        box.appendChild(el("div", c[1]));
        L.circleMarker([lat, lon], {
          radius: c[0] === "transport" ? 5 : 4, color: "#0d1117", weight: 1,
          fillColor: POI[c[0]].color, fillOpacity: 0.95,
        }).bindPopup(box).addTo(groups[c[0]]);
      });
      status("W promieniu " + radius + " m: przystanki " + counts.transport + ", sklepy " + counts.shop +
        ", usługi " + counts.service + " (OpenStreetMap / Overpass).");
    }

    function load() {
      if (loaded || loading) return;
      loading = true;
      var key = "poi:" + ctx.center[0].toFixed(5) + "," + ctx.center[1].toFixed(5) + "," + radius;
      var cached = null;
      try { cached = JSON.parse(sessionStorage.getItem(key) || "null"); } catch (e) { cached = null; }
      if (cached) { loaded = true; draw(cached); return; }
      status("Wczytuję punkty okolicy…");
      fetch("https://overpass-api.de/api/interpreter", {
        method: "POST", body: new URLSearchParams({ data: query(ctx.center, radius) }),
      })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (j) {
          loaded = true;
          try { sessionStorage.setItem(key, JSON.stringify(j.elements || [])); } catch (e) { /* pełna pamięć */ }
          draw(j.elements || []);
        })
        .catch(function () { status("Punkty okolicy niedostępne (brak internetu lub Overpass zajęty)."); })
        .finally(function () { loading = false; });
    }
    ctx.map.on("overlayadd", function (e) {
      if (Object.keys(groups).some(function (k) { return groups[k] === e.layer; })) load();
    });
    if (on) load();
    return { load: load, groups: groups };
  }

  window.REMap = { fmt: fmt, num: num, el: el, api: api, jsonBody: jsonBody, keepScroll: keepScroll,
                   create: create };
})();
