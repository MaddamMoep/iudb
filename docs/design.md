# Design

iudb uses [Pico CSS](https://picocss.com) (vendored, dark theme) with its own layer in
`core/static/iudb/css/app.css`. There is no build step: plain CSS with custom properties.
This page lists the colours and components, so new pages look like the existing ones.

## Colours

The theme ("ice crystals in deep space") overrides Pico's variables at the top of `app.css`:
a dark blue background with a faint star field, ice blue as primary colour, cards with a thin
light border (`--line`).

| Variable | Use |
|---|---|
| `--pico-primary`, `--pico-primary-background` | links, active pills, primary buttons (dark text on ice blue) |
| `--line` | hairline around cards, panels and tiles |
| `--text-strong` | big numbers and highlighted values |
| `--res-iron`, `--res-chem`, `--res-ice`, `--res-life` | iron, chemicals, ice and life conditions in bars and meters |
| `--kind-*` | tech tree kinds (research, building, ship, defense, other) |
| `--dip-*`, `--reserved` | diplomacy status and reservations |

Rating badges (`.rating-outstanding`, `-very-good`, `-medium`, `-weak`, `-ice`) are translucent with a coloured
border; keep that style for new status badges.

## Components

| Class | What | Example |
|---|---|---|
| `.page-head` | page title with links on the right; links in its `<nav>` become pills | most list pages |
| `nav.subnav` | pills for sub-pages or modes; mark the current one with `aria-current="page"` | universe, economy |
| `.stats` with `article` or `a.tile` | key figures; a tile may link, with `.icon`, `.num`, `.sub` | start page, universe |
| `.hero` | greeting box with actions | start page |
| `.panel` with `.rows` | card with a header and a list of rows (`.main`, `.end`) | start page |
| `.orb` (`.big`, `.mini`) with `t-<planet type slug>` | planet sphere coloured by type | start page, planet page, scan list |
| `.meter` (`.iron`, `.chem`, `.ice`, `.life`) | labelled bar, full width = 200 %, a line marks 100 % | planet page |
| `.cellbar` | small bar under a number in a table cell, `style="--v: <percent>"`; `.pct` scales to 100 % | scan list, statistics |
| `.facts` / `.fact` (`.wide`) | small boxes with a label and a value | tech item page, planet page |
| `.chips` / `.chip` | small tags, e.g. costs | tech tree |
| `form.filters` | filter fields in one compact row inside a card; wrap a checkbox as `<label class="check">{{ field }} {{ field.label }}</label>`; a link at the end (e.g. "zurücksetzen") becomes a small pill on the right | scan list, players, tech tree |
| `details.dropdown.ticks` | fold-out list of checkboxes inside `form.filters`; `data-ticks="<label>"` keeps the number in the summary | scan list ("Muss", "Ohne") |
| `.tools-row` | row of small disclosures (`<details>` with a pill summary) and saved filters; an open one takes the full width | scan list |
| `.admin-actions` | card with admin buttons of a detail page | pasted text |

Values for `--v` must be plain numbers: use `|floatformat:'0u'` (no localisation) in templates.

The main navigation marks the current section through `nav_section` from
`core/context_processors.py`; add new top-level paths to `NAV_SECTIONS` there.

Phones: see [mobile.md](mobile.md).
