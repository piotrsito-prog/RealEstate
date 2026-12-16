// Mapa okolicy (WEB-14): komunikacja miejska (kafelki ÖPNVKarte) oraz przystanki, sklepy
// i usługi z Overpass — warstwy punktów włączone od razu.
// GEO-03 / WEB-16: „Zmień lokalizację” włącza przeciąganie znacznika (tylko w trybie edycji,
// żeby nie przesunąć go przypadkiem); pozycja trafia do formularza „Zapisz lokalizację”.
(function () {
  "use strict";
  var dataEl = document.getElementById("map-data");
  if (!dataEl || !window.REMap) return;
  var data = JSON.parse(dataEl.textContent);
  var ctx = window.REMap.create(data, { poiOn: true, poiStatus: document.getElementById("poi-status") });

  var editBtn = document.getElementById("loc-edit");
  var form = document.getElementById("loc-form");
  if (!editBtn || !form || !ctx || !ctx.marker) return;
  var lat = document.getElementById("loc-lat"), lon = document.getElementById("loc-lon");
  var save = document.getElementById("loc-save"), cancel = document.getElementById("loc-cancel");
  var start = ctx.marker.getLatLng();

  function vis(node, on) { node.hidden = false; node.style.display = on ? "" : "none"; }
  function setEditing(on) {
    vis(editBtn, !on);
    vis(form, on);
    vis(cancel, on);
    if (on) ctx.marker.dragging.enable(); else ctx.marker.dragging.disable();
  }
  function show(ll) {
    lat.value = ll.lat.toFixed(6);
    lon.value = ll.lng.toFixed(6);
    save.textContent = "Zapisz lokalizację: " + lat.value + ", " + lon.value;
  }
  editBtn.addEventListener("click", function () { setEditing(true); });
  cancel.addEventListener("click", function () {
    ctx.marker.setLatLng(start);
    show(start);
    save.textContent = "Zapisz lokalizację";
    setEditing(false);
  });
  ctx.marker.on("dragend", function () { show(ctx.marker.getLatLng()); });
  // klik na mapie w trybie edycji przenosi znacznik
  ctx.map.on("click", function (e) {
    if (!ctx.marker.dragging.enabled()) return;
    ctx.marker.setLatLng(e.latlng);
    show(e.latlng);
  });
  setEditing(!data.location || !data.location.located);
})();
