// Mapa okolicy (WEB-14): komunikacja miejska (kafelki ÖPNVKarte) oraz przystanki, sklepy
// i usługi z Overpass — warstwy punktów włączone od razu.
(function () {
  "use strict";
  var dataEl = document.getElementById("map-data");
  if (!dataEl || !window.REMap) return;
  var data = JSON.parse(dataEl.textContent);
  window.REMap.create(data, { poiOn: true, poiStatus: document.getElementById("poi-status") });
})();
