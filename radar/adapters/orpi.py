"""Explicit local zero count beside neighbouring-town suggestions."""
import re
from urllib.parse import unquote, urlsplit


def local_empty(url, page, fold):
    match = re.fullmatch(r"/location-immobiliere-([^/]+)/louer-(?:maison|appartement)/?", urlsplit(url).path)
    if not match:
        return False
    town = re.escape(fold(unquote(match[1])))
    # Orpi prints the local count and immediately follows its local results
    # heading with the neighbouring municipalities' section when the count is zero.
    return bool(re.search(rf"\b0 decouvrez tou(?:te)?s nos (?:maisons|appartements) a louer a {town} "
                          rf"(?:maisons|appartements) a louer dans les communes a proximite d(?:e)? {town}\b",
                          fold(" ".join(page.words))))
