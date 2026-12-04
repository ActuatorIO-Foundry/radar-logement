"""Agency attribution printed on an individual FNAIM Var listing."""
import re
from urllib.parse import urlsplit


_PORTFOLIO = re.compile(r"(/agence-immobiliere-\d+-[\w-]+/)[1-9]\d*/?", re.I)


def catalogue_links(url, page, details, following, denied):
    portfolio = _PORTFOLIO.fullmatch(urlsplit(url).path)
    if portfolio:
        following = [link for link in following
                     if (target := _PORTFOLIO.fullmatch(urlsplit(link).path))
                     and target[1] == portfolio[1]]
    return details, following


def agency_name(page):
    names = set()
    for heading, name, link_label in zip(page.words, page.words[1:], page.words[2:]):
        if (heading.casefold() == "ce bien est proposé par"
                and link_label.casefold().replace("’", "'") == "voir les biens de l'agence"
                and re.fullmatch(r"[\wÀ-ÿ &'’.,()/-]{2,100}", name)
                and any(character.isalpha() for character in name)):
            names.add(name)
    return names.pop() if len(names) == 1 else None
