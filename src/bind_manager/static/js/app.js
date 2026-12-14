/* Errores de HTMX visibles y accionables. Sin dependencias. */
(function () {
  "use strict";

  var HIDE_AFTER_MS = 6000;

  function showError(message) {
    var box = document.getElementById("net-error");
    if (!box) {
      return;
    }
    box.textContent = message;
    box.classList.remove("hidden");
    window.setTimeout(function () {
      box.classList.add("hidden");
    }, HIDE_AFTER_MS);
  }

  document.addEventListener("htmx:responseError", function (event) {
    var status = event.detail && event.detail.xhr ? event.detail.xhr.status : 0;
    showError("La operación falló (HTTP " + status + "). Revisa la sesión y la red de administración.");
  });

  document.addEventListener("htmx:sendError", function () {
    showError("Sin conexión con el servidor. Reintenta en unos segundos.");
  });
})();
