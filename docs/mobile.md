# Mobile devices

iudb is meant to work on a phone as well as on a desktop. There is no separate mobile site: the
same server-rendered pages adapt through CSS (`core/static/iudb/css/app.css`) and a small script
(`core/static/iudb/js/app.js`). Every page still works without JavaScript.

## How the layout adapts

| Topic | Behaviour below 768 px width | Where |
|---|---|---|
| Top navigation | Collapses into a "☰ Menü" button; the user menu opens inline | `core/base.html`, `app.js` |
| Tables | Every table sits in `<div class="overflow-auto">` (or `table-scroll`) and scrolls sideways; the first column stays visible | all list and detail templates |
| Filter forms | Wrapped in `<details class="filter-panel">`; closed unless a filter is active, always open on wide screens | scan list, unscanned planets, player list, tech tree list |
| Tech tree map | Pans with one finger, zooms with two (pinch); smaller minimap; the info box spans the width | `techmap.js`, `app.css` |
| Small map on a tech page | Vertical swipes scroll the page instead of panning the map | `app.css` (`touch-action: pan-y`) |
| Touch targets | On touch screens (`pointer: coarse`) inline buttons, chips, subnav links and zoom buttons get bigger | `app.css` |
| Start page, planet page | Tiles and panels stack in one column; the score box of a planet moves below its name | `core/home.html`, `scans/planet_detail.html`, `app.css` |
| Paste page | Button "Aus Zwischenablage einfügen" (needs HTTPS and the browser's permission); the text field turns off auto-correction and capitalisation | `ingest/templates/ingest/paste_form.html`, `ingest/forms.py` |
| Bookmarklet | The paste page shows the code to copy and how to add it on Android and iOS (bookmark with the code as address; Android: start it by typing its name in the address bar). The popup opens as a new tab on phones | `ingest/templates/ingest/paste_form.html`, `ingest/templates/ingest/bookmarklet.html`, `core/static/iudb/js/bookmarklet.js` |
| Userscript | Passive capture works on phones only with a userscript manager: Firefox for Android with Violentmonkey, or the Safari app "Userscripts" on iOS (not Chrome for Android). The status badge is small and sits in the bottom left; the token is set with a prompt | `ingest/templates/ingest/iudb.user.js`, `accounts/templates/accounts/profile.html` |

Rules for new templates:

- Wrap every table in `<div class="overflow-auto">`, except tables nested inside a table cell.
  `tests/test_mobile.py` checks the main list pages.
- Put a large filter form into `<details class="filter-panel">` with `open` when a filter is set.
- Use `.inline-form` for small row buttons so they get the larger touch size.

## Test checklist

Use real devices where possible, otherwise the browser's device emulation (Chrome/Edge: F12,
"Toggle device toolbar", e.g. 390 × 844). Check with a member account that has data.

- [ ] Navigation: menu button opens and closes, all links reachable, user menu (Profil,
      Abmelden) works, Escape closes it.
- [ ] Scan list, player list, economy, transfers, system view: tables scroll sideways, the first
      column stays in place, nothing overflows the page width.
- [ ] Filters: closed by default on the phone, open after filtering, htmx updates still work.
- [ ] Tech tree map: pan with one finger, pinch to zoom, tap a node selects it, double tap opens
      it; the small map on a tech page does not block scrolling.
- [ ] Path planner: steps readable, buttons reachable.
- [ ] Paste on Android (Chrome) and iOS (Safari): in the game long-press, "Alles auswählen",
      "Kopieren"; in iudb long-press the text field and "Einfügen", or use
      "Aus Zwischenablage einfügen". The result must match the same paste from a desktop.
- [ ] File upload: choose a saved JSON file from the phone's file manager.
- [ ] Reservations: "verlängern", "freigeben" and "löschen" are easy to hit.
- [ ] Desktop still looks unchanged.

Bookmarklet "An iudb senden", on Android (Chrome, Firefox) and iOS (Safari):

- [ ] Add it as described on the paste page (bookmark with the code as address).
- [ ] Start it on a game page: from the address bar (type the bookmark's name, Android) and
      from the bookmarks menu. Note which way works.
- [ ] iudb opens as a popup or a new tab and shows the result; the game tab stays as it was.
- [ ] Send at least a geo report, the research overview and a system view; each is recognized
      like the same page sent from the desktop.
- [ ] Logged out of iudb: the popup shows the hint to log in first, not the login page.

Userscript, on Firefox for Android with Violentmonkey and on iOS with the Safari app
"Userscripts" (Chrome for Android has no userscript manager):

- [ ] Install from the profile ("Userscript installieren"); the manager shows the script.
- [ ] In the game the badge appears bottom left; the token prompt accepts a personal token.
- [ ] Open research, buildings and a system view: the badge counts up, and the pastes appear
      in iudb ("per Userscript" in the audit log).
- [ ] The game itself behaves as without the script.

Afterwards an admin can see in the web server's access log which device and browser sent
what (user agent on `/einfuegen/senden/` and `/einfuegen/erfassen/`).
