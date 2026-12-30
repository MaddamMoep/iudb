{% autoescape off %}// ==UserScript==
// @name         {{ name }}
// @namespace    {{ script_url }}
// @version      {{ version }}
// @description  Sendet Forschung, Gebäude, Werft, Rangliste, Galaxieansichten, Planetenstatus, Flotte, Flottenberichte, Allianz (Mitglieder, Diplomatie, Kasse) und Herrscherinfo, die du im Spiel öffnest, an iudb. Keine eigenen Anfragen ans Spiel; private Nachrichten bleiben im Spiel.
{% for match in matches %}// @match        {{ match }}
{% endfor %}// @connect      {{ connect }}
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @grant        GM.xmlHttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM.getValue
// @grant        GM.setValue
// @updateURL    {{ script_url }}
// @downloadURL  {{ script_url }}
// ==/UserScript==

// Passive capture for iudb (design rule 8): forwards only what this tab loads anyway.
// - No request to the game of its own, no clicks, no navigation.
// - Only GET responses of the listed API paths; private messages, notepad and account stay in the game.
// - Game cookies and passwords never leave the browser; iudb gets the response body, its URL, the
//   version of this script and the game id of the logged-in player, so iudb stores personal pages only
//   for the member they belong to.
(function () {
  "use strict";

  var CONFIG = {{ config }};
  var CHANNEL = "iudb-capture";
  var gm = typeof GM !== "undefined" ? GM : {};

  function getValue(key, fallback) {
    if (typeof GM_getValue === "function") return Promise.resolve(GM_getValue(key, fallback));
    if (gm.getValue) return Promise.resolve(gm.getValue(key, fallback));
    return Promise.resolve(fallback);
  }

  function setValue(key, value) {
    if (typeof GM_setValue === "function") return Promise.resolve(GM_setValue(key, value));
    if (gm.setValue) return Promise.resolve(gm.setValue(key, value));
    return Promise.resolve();
  }

  function httpRequest(options) {
    var send = typeof GM_xmlhttpRequest === "function" ? GM_xmlhttpRequest : gm.xmlHttpRequest;
    if (!send) {
      options.onerror();
      return;
    }
    send(options);
  }

  // --- runs in the page: wraps fetch and hands matching responses to this script ---------------
  function pageHook(hosts, paths, channel) {
    var original = window.fetch;
    if (typeof original !== "function" || original.__iudb) return;
    var wrapped = function (input, init) {
      var promise = original.apply(this, arguments);
      try {
        var method = (init && init.method) || (input && typeof input === "object" && input.method) || "GET";
        if (String(method).toUpperCase() === "GET") {
          // registered before the page's own handlers, so the body is cloned before it is read
          promise.then(function (response) {
            try {
              var raw = response.url || (input && typeof input === "object" && input.url) || String(input);
              var url = new URL(raw, location.href);
              if (!response.ok || hosts.indexOf(url.host) < 0 || paths.indexOf(url.pathname) < 0) return;
              response.clone().text().then(function (text) {
                window.postMessage({ channel: channel, url: url.href, text: text }, location.origin);
              }, function () {});
            } catch (error) { /* never disturb the game */ }
          }, function () {});
        }
      } catch (error) { /* never disturb the game */ }
      return promise;
    };
    wrapped.__iudb = true;
    window.fetch = wrapped;
  }

  var hook = document.createElement("script");
  hook.textContent = "(" + pageHook.toString() + ")(" +
    JSON.stringify(CONFIG.hosts) + "," + JSON.stringify(CONFIG.paths) + "," + JSON.stringify(CHANNEL) + ");";
  (document.head || document.documentElement).appendChild(hook);
  hook.remove();

  // --- runs in the userscript: queue, send, status badge ---------------------------------------
  var state = { token: "", paused: false, blocked: false, sent: 0, message: "", player: null, wrongPlayer: false };
  var lastText = {};  // URL -> last body sent, so a revisit with the same data sends nothing (but see repeatPaths)
  // URL -> time of the last send. The game reloads some views in the background (/research about
  // every 30 seconds, with a slightly different body each time); send each URL at most once per
  // CONFIG.minInterval seconds. Galaxy systems have a URL each, so browsing them is not slowed.
  // Paths in CONFIG.instantPaths are not reloaded in the background: a changed body goes at once.
  // Paths in CONFIG.repeatPaths: an unchanged body goes again after CONFIG.minInterval, so iudb can
  // note that the system was seen again.
  var lastSent = {};
  var queue = [];
  var busy = false;
  var badge = null;

  // Another player logged in (or another token): forget what was sent and start over.
  function startOver() {
    lastText = {};
    lastSent = {};
    state.wrongPlayer = false;
  }

  function notePlayer(text) {
    var id;
    try { id = JSON.parse(text).playerId; } catch (error) { return; }
    if (typeof id !== "number" || id === state.player) return;
    if (state.player !== null) startOver();
    state.player = id;
    render();
  }

  function enqueue(item) {
    item.player = state.player;
    item.version = CONFIG.version;
    queue.push(item);
    next();
  }

  window.addEventListener("message", function (event) {
    var data = event.data;
    // Check the origin, not event.source: Tampermonkey's sandbox wraps `window` in a proxy, so
    // event.source (the page's window) never equals it there and every message was dropped.
    if (event.origin !== location.origin || !data || data.channel !== CHANNEL) return;
    if (typeof data.url !== "string" || typeof data.text !== "string" || !data.text.trim()) return;
    var path = new URL(data.url).pathname;
    var namesPlayer = CONFIG.playerPaths.indexOf(path) >= 0;
    if (namesPlayer) notePlayer(data.text);  // also while paused or when the page is not sent again
    if (state.paused || state.blocked || !state.token) return;
    var now = Date.now();
    var recent = lastSent[data.url] && now - lastSent[data.url] < CONFIG.minInterval * 1000;
    if (lastText[data.url] === data.text) {
      if (recent || CONFIG.repeatPaths.indexOf(path) < 0) return;
    } else if (recent && CONFIG.instantPaths.indexOf(path) < 0) return;
    lastText[data.url] = data.text;
    lastSent[data.url] = now;
    var item = { url: data.url, text: data.text };
    if (namesPlayer || CONFIG.sharedPaths.indexOf(path) >= 0) enqueue(item);
    else setTimeout(function () { enqueue(item); }, CONFIG.playerWait * 1000);  // until the player is known
  });

  function next() {
    if (busy || !queue.length || state.paused || state.blocked || !state.token) return;
    busy = true;
    var item = queue.shift();
    httpRequest({
      method: "POST",
      url: CONFIG.captureUrl,
      headers: { "Content-Type": "application/json", "Authorization": "Bearer " + state.token },
      data: JSON.stringify(item),
      timeout: 30000,
      onload: function (response) { done(response.status, response.responseText, item); },
      onerror: function () { done(0, "", item); },
      ontimeout: function () { done(0, "", item); },
    });
  }

  function done(status, body, item) {
    var answer = {};
    try { answer = JSON.parse(body); } catch (error) { /* not JSON */ }
    if (status >= 200 && status < 300 && answer.wrong_player) {
      if (item.player === state.player) {
        state.wrongPlayer = true;
        state.message = answer.message;
      }
    } else if (status >= 200 && status < 300) {
      state.sent += 1;
      state.message = answer.message || "Gesendet.";
    } else {
      delete lastText[item.url];  // try again on the next visit
      delete lastSent[item.url];
      state.message = answer.message || (status ? "Fehler " + status : "iudb nicht erreichbar.");
      if (status === 401 || status === 403) {
        state.blocked = true;  // wrong token or switched off: stop until the token is set again
        queue = [];
      }
    }
    busy = false;
    render();
    next();
  }

  function render() {
    if (!badge) return;
    var color, text;
    if (!state.token) { color = "#e04040"; text = "iudb: Schlüssel fehlt"; }
    else if (state.blocked) { color = "#e04040"; text = "iudb: gestoppt"; }
    else if (state.paused) { color = "#999999"; text = "iudb: Pause"; }
    else if (state.wrongPlayer) { color = "#e0a030"; text = "iudb: anderer Spieler"; }
    else { color = "#40c040"; text = "iudb " + state.sent; }
    badge.dot.style.color = color;
    badge.text.textContent = text;
    var hint = !state.token || state.blocked ? "Tippen: Schlüssel setzen" : state.paused ? "Tippen: fortsetzen" : "Tippen: pausieren";
    badge.label.title = (state.message ? state.message + "\n" : "") + hint;
  }

  function setToken() {
    var value = window.prompt("iudb-Zugangsschlüssel (im iudb-Profil erstellen: " + CONFIG.profileUrl + ")", "");
    if (value === null) return;
    state.token = value.trim();
    state.blocked = false;
    startOver();
    state.message = state.token ? "Schlüssel gespeichert." : "Schlüssel entfernt.";
    setValue("token", state.token);
    render();
  }

  function createBadge() {
    var box = document.createElement("div");
    box.style.cssText = "position:fixed;left:6px;bottom:6px;z-index:2147483647;display:flex;gap:2px;" +
      "font:12px/1.5 system-ui,sans-serif;background:rgba(15,25,40,.85);border-radius:6px;opacity:.85";
    var buttonStyle = "all:unset;cursor:pointer;padding:2px 6px;color:#fff";
    var label = document.createElement("button");
    label.type = "button";
    label.style.cssText = buttonStyle;
    var dot = document.createElement("span");
    dot.textContent = "● ";
    var text = document.createElement("span");
    label.appendChild(dot);
    label.appendChild(text);
    var gear = document.createElement("button");
    gear.type = "button";
    gear.textContent = "⚙";
    gear.title = "Zugangsschlüssel setzen";
    gear.style.cssText = buttonStyle;
    label.addEventListener("click", function () {
      if (!state.token || state.blocked) { setToken(); return; }
      state.paused = !state.paused;
      setValue("paused", state.paused);
      render();
    });
    gear.addEventListener("click", setToken);
    box.appendChild(label);
    box.appendChild(gear);
    document.body.appendChild(box);
    badge = { label: label, dot: dot, text: text };
    render();
  }

  Promise.all([getValue("token", ""), getValue("paused", false)]).then(function (values) {
    state.token = values[0] || "";
    state.paused = !!values[1];
    render();
    next();
  });

  if (document.body) createBadge();
  else document.addEventListener("DOMContentLoaded", createBadge);
})();
{% endautoescape %}