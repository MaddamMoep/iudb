// Small progressive enhancements for all pages. Every page works without this script.
(function () {
  "use strict";

  const narrow = window.matchMedia("(max-width: 768px)");

  // Collapsible top navigation on small screens. The CSS hides the links only when <html> has the
  // class "js" (set inline in the base layout), so without JavaScript they stay visible.
  function initNav() {
    const topbar = document.querySelector(".topbar");
    const toggle = topbar && topbar.querySelector(".nav-toggle");
    if (!toggle) return;
    const setOpen = (open) => {
      topbar.classList.toggle("nav-open", open);
      toggle.setAttribute("aria-expanded", String(open));
    };
    toggle.addEventListener("click", () => setOpen(!topbar.classList.contains("nav-open")));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
    narrow.addEventListener("change", () => setOpen(false));
  }

  // Filter panels (<details class="filter-panel">) are always open on wide screens. On small
  // screens they stay as the server rendered them: open only when a filter is active.
  function initFilterPanels() {
    const panels = document.querySelectorAll("details.filter-panel");
    const apply = () => { if (!narrow.matches) panels.forEach((d) => { d.open = true; }); };
    apply();
    narrow.addEventListener("change", apply);
  }

  // "Aus Zwischenablage einfügen": reads the clipboard into a textarea. Long-pressing a large
  // textarea on a phone is fiddly. Needs HTTPS (or localhost) and the browser's permission.
  function initClipboardButtons() {
    document.querySelectorAll("[data-paste-into]").forEach((button) => {
      const target = document.getElementById(button.dataset.pasteInto);
      if (!target || !navigator.clipboard || !navigator.clipboard.readText) return;
      button.hidden = false;
      button.addEventListener("click", async () => {
        try {
          const text = await navigator.clipboard.readText();
          if (!text) { alert("Die Zwischenablage ist leer."); return; }
          target.value = text;
          target.dispatchEvent(new Event("input", {bubbles: true}));
        } catch (err) {
          alert("Kein Zugriff auf die Zwischenablage. Bitte lange in das Textfeld tippen und „Einfügen“ wählen.");
        }
      });
    });
  }

  // "+ weiteres Schiff": copies a <template> row into a container, numbering it with the next
  // free index ("__N__"). Without JavaScript the form shows a few blank rows instead.
  function initAddRowButtons() {
    document.querySelectorAll("[data-add-row]").forEach((button) => {
      const container = document.getElementById(button.dataset.addRow);
      const template = document.getElementById(button.dataset.template);
      if (!container || !template) return;
      button.hidden = false;
      button.addEventListener("click", () => {
        const index = Number(container.dataset.next || container.children.length);
        container.dataset.next = String(index + 1);
        container.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__N__", String(index)));
        const select = container.lastElementChild && container.lastElementChild.querySelector("select");
        if (select) select.focus();
      });
    });
  }

  // Collapsible row groups (e.g. a member's planets in the economy overview): the button toggles
  // the class "collapsed" on the element it names. Groups start collapsed; without JavaScript the
  // button stays hidden and all rows are shown.
  function initGroupToggles() {
    document.querySelectorAll("[data-toggle-group]").forEach((button) => {
      const group = document.getElementById(button.dataset.toggleGroup);
      if (!group) return;
      const setOpen = (open) => {
        group.classList.toggle("collapsed", !open);
        button.setAttribute("aria-expanded", String(open));
      };
      button.hidden = false;
      setOpen(false);
      button.addEventListener("click", () => setOpen(group.classList.contains("collapsed")));
    });
  }

  // The bookmarklet button on the paste page is meant to be dragged into the bookmarks, not
  // clicked here: on an iudb page it would send nothing. Explain that instead.
  function initBookmarkletButtons() {
    document.querySelectorAll("[data-bookmarklet]").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        if (link.nextElementSibling && link.nextElementSibling.matches(".bookmarklet-hint")) return;
        const hint = document.createElement("small");
        hint.className = "bookmarklet-hint muted";
        hint.textContent = " Nicht hier klicken: in die Lesezeichen ziehen und im Spiel-Tab benutzen.";
        link.after(hint);
      });
    });
  }

  // "Schiffe im Ranking": the value fields of a row only take input while its mode is "eigene
  // Werte". Without JavaScript they stay editable and the server ignores them in other modes.
  function initShipValueRows() {
    document.querySelectorAll("[data-ship-mode]").forEach((select) => {
      const row = select.closest("tr");
      if (!row) return;
      const apply = () => {
        row.querySelectorAll("[data-ship-cost]").forEach((input) => { input.disabled = select.value !== "custom"; });
      };
      apply();
      select.addEventListener("change", apply);
    });
  }

  // Tick lists in a filter form ("Muss", "Ohne"): the summary shows how many are ticked. The
  // server renders the number; this keeps it right while htmx only replaces the table.
  function initTickCounts() {
    document.querySelectorAll("details[data-ticks]").forEach((details) => {
      const summary = details.querySelector("summary");
      details.addEventListener("change", () => {
        const count = details.querySelectorAll("input:checked").length;
        summary.textContent = details.dataset.ticks + (count ? ` (${count})` : "");
      });
    });
  }

  function init() {
    initNav();
    initBookmarkletButtons();
    initFilterPanels();
    initClipboardButtons();
    initAddRowButtons();
    initGroupToggles();
    initShipValueRows();
    initTickCounts();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
