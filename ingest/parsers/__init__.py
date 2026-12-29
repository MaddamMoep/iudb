"""Parsers for pasted game pages.

Each parser subclasses ``Parser`` and registers itself with ``@register``.
New parser: add a module to this package and list it in ``MODULES``.
"""

import importlib

MODULES = [
    "ingest.parsers.geo_report",
    "ingest.parsers.research_info",
    "ingest.parsers.research_overview",
    "ingest.parsers.alliance_members",
    "ingest.parsers.building_info",
    "ingest.parsers.galaxy",
    "ingest.parsers.highscore",
    "ingest.parsers.diplomacy",
    "ingest.parsers.api_json",
    "ingest.parsers.api_player",
    "ingest.parsers.api_alliance",
    "ingest.parsers.planet_status",
    "ingest.parsers.economy_page",
    "ingest.parsers.transport_report",
    "ingest.parsers.ship_transfer_report",
    "ingest.parsers.alliance_treasury",
    "ingest.parsers.government",
    "ingest.parsers.genetics",
    "ingest.parsers.fleet_overview",
    "ingest.parsers.planet_detail",
    "ingest.parsers.ship_info",
    "ingest.parsers.shipyard",
]


def load_all():
    for module in MODULES:
        importlib.import_module(module)
