"""Hooks for publishers whose public pages differ from the generic HTML reader."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from . import crous, fnaim_var, orpi

if TYPE_CHECKING:
    from ..discover import Page


@dataclass(frozen=True)
class HTMLAdapter:
    parse_detail: Callable[[Page, dict, Callable], dict] | None = None
    catalogue_links: Callable[[str, Page, list, list, set], tuple[list, list]] | None = None
    city_hint: Callable[[str], str | None] | None = None
    local_empty: Callable[[str, Page, Callable], bool] | None = None
    option: str | None = None
    catalogue_url: str | None = None
    access_context: Callable[[bool], AbstractContextManager] | None = None
    agency_name: Callable[[Page], str | None] | None = None


_STANDARD = HTMLAdapter()
_ADAPTERS = {
    "fnaim-var.com": HTMLAdapter(agency_name=fnaim_var.agency_name, catalogue_links=fnaim_var.catalogue_links),
    "orpi.com": HTMLAdapter(local_empty=orpi.local_empty),
    crous.DOMAIN: HTMLAdapter(parse_detail=crous.parse_detail, catalogue_links=crous.catalogue_links,
                             city_hint=crous.card_city, option="studentHousing", catalogue_url=crous.CATALOGUE_URL,
                             access_context=crous.student_access),
}


def for_url(url: str) -> HTMLAdapter:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return _STANDARD
    return _ADAPTERS.get(host.removeprefix("www."), _STANDARD)


def enabled(url: str, criteria: Mapping) -> bool:
    option = for_url(url).option
    return option is None or criteria.get(option) is True


def shared_catalogues(criteria: Mapping) -> list[str]:
    return [entry.catalogue_url for entry in _ADAPTERS.values()
            if entry.catalogue_url and (entry.option is None or criteria.get(entry.option) is True)]


def access_scope(criteria: Mapping) -> ExitStack:
    scope = ExitStack()
    for entry in _ADAPTERS.values():
        if entry.access_context:
            scope.enter_context(entry.access_context(entry.option is None or criteria.get(entry.option) is True))
    return scope
