// Popup of the bookmarklet "An iudb senden" (ingest/bookmarklet.html).
// Reports "ready" to the game tab that opened this window, takes the page text it sends back and
// submits it with this page's CSRF token. Accepts messages only from the opener and only from the
// game's origins, so no other site can push text into a member's account.
(function () {
  "use strict";

  const form = document.getElementById("bookmarklet-form");
  const status = document.getElementById("bookmarklet-status");
  const origins = JSON.parse(document.getElementById("game-origins").textContent);
  const opener = window.opener;
  if (!form || !status) return;
  if (!opener) {
    status.textContent = "Diese Seite wird über das Lesezeichen im Spiel-Tab geöffnet. Öffne im Spiel die "
      + "Seite, die du senden willst, und tippe dort auf das Lesezeichen „An iudb senden“.";
    return;
  }

  let done = false;
  window.addEventListener("message", (event) => {
    if (done || event.source !== opener || !origins.includes(event.origin)) return;
    const data = event.data;
    if (!data || data.type !== "iudb-page" || typeof data.text !== "string") return;
    done = true;
    form.elements.text.value = data.text;
    form.elements.url.value = typeof data.url === "string" ? data.url.slice(0, 300) : "";
    status.textContent = "Wird ausgewertet …";
    form.submit();
  });
  // A wrong target origin is dropped silently, so only the game ever sees "ready".
  origins.forEach((origin) => opener.postMessage("iudb-ready", origin));
  setTimeout(() => {
    if (!done) {
      status.textContent = "Vom Spiel kam nichts an. Das Lesezeichen funktioniert nur im Spiel-Tab "
        + "(Spiel-URL in den Einstellungen: " + origins.join(", ") + ").";
    }
  }, 5000);
})();
