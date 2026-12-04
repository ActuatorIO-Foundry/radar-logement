"""Reconstitue les erreurs attestées par les anciens journaux lors de leur lecture."""
import re
from collections import defaultdict

from .coverage import error_report
from .sources import PUBLISHERS, is_detail, manual_lead, publisher


# Les versions 1.0–1.4 écrivaient « Zone · URL : motif » lors de la découverte
# et « URL · motif » lors d'une nouvelle lecture du stock.
_URL_WARNING = re.compile(r"(?:[^·\n]+ · )?(https?://\S+) (?:[:·]) (.+)")
_UNINSPECTED = re.compile(r"(.+) · Inspection bornée : (\d+) lien\(s\) supplémentaire\(s\) repéré\(s\) sans inspection\.")
_SITE_TAG = re.compile(r"(?<!\S)(" + "|".join(re.escape(p.name) for p in PUBLISHERS) + r") · ")
_READ_ERRORS = (
    "Accès réseau impossible", "Résolution DNS impossible", "Résolution vers une adresse non publique refusée",
    "Le certificat TLS", "Le proxy n’a pas établi", "Accès refusé par robots.txt", "robots.txt HTTP ",
    "robots.txt renvoie une page HTML", "L’éditeur interdit le suivi des liens", "Page de contrôle d’accès",
    "Catalogue retiré (HTTP ", "Page de catalogue introuvable", "Page sans contenu locatif lisible",
    "Page illisible (", "Lecture impossible (", "Page trop volumineuse", "Encodage de transport non pris en charge",
    "La ressource n’est pas une page HTML", "Boucle de redirections", "Trop de redirections",
    "La destination n’est plus le catalogue d’origine", "Redirection vers ", "Redirection de robots.txt ",
    "Redirection sans cible",
)


def _read_error(reason, detail):
    # 404 ou 410 sur la fiche elle-même attestent son retrait. Une autre page
    # renvoyant ce même code après redirection ne permet pas de vérifier la fiche.
    if detail and re.fullmatch(r"HTTP (?:404|410)\.?", reason):
        return False
    return reason.startswith(_READ_ERRORS) or re.match(r"HTTP [45]\d{2}\b", reason) is not None


def annotate_historical_errors(run):
    stats = run.get("stats")
    if run.get("status") not in {"completed", "partial", "failed", "interrupted"} or not isinstance(stats, dict):
        return
    if "detailLeads" not in stats:
        leads = {}
        for warning in stats.get("warnings", []):
            match = _URL_WARNING.fullmatch(warning) if isinstance(warning, str) else None
            if not match:
                continue
            url, reason = match.groups()
            if _read_error(reason, True) or reason.startswith(("commune non vérifiée", "commune homonyme")):
                lead = manual_lead(url, reason)
                if lead:
                    leads.setdefault(url, lead)
        if leads:
            stats["detailLeads"] = list(leads.values())
    if "siteErrors" in stats or "siteErrors" in run:
        return
    totals = defaultdict(set)
    remaining = defaultdict(set)
    zones = run.get("settings", {}).get("zones", {})
    for warning in stats.get("warnings", []):
        if not isinstance(warning, str):
            continue
        quota = _UNINSPECTED.fullmatch(warning)
        if quota and quota[1] in zones:
            remaining[quota[1]].add(int(quota[2]))
        match = _URL_WARNING.fullmatch(warning)
        if not match:
            continue
        url, reason = match.groups()
        source = publisher(url)
        if not source:
            continue
        detail = is_detail(url)
        if _read_error(reason, detail):
            totals[source.name].add(("Fiche · " if detail else "Catalogue · ") + reason)

    for row in stats.get("coverage", run.get("coverage", [])):
        if not isinstance(row, dict) or "siteErrors" in row:
            continue
        errors = defaultdict(set)
        # Le libellé de la commune est une preuve d'attribution pour ces seuls
        # catalogues. Les liens repérés par une agence peuvent viser une autre ville.
        parts = _SITE_TAG.split(row.get("detail") or "")
        for site, message in zip(parts[1::2], parts[2::2]):
            reason = message.strip()
            if _read_error(reason, detail=False):
                errors[site].add("Catalogue · " + reason)
                totals[site].add("Catalogue · " + reason)
        row.update(siteErrors=error_report(errors), siteErrorsPartial=True)
        planned, attempted = row.get("cataloguesPlanned"), row.get("cataloguesAttempted")
        if (run["status"] != "interrupted" and "coverage" in stats and
                type(planned) is int and type(attempted) is int and 0 <= attempted <= planned):
            row.setdefault("cataloguesSkipped", planned - attempted)
    stats.update(siteErrors=error_report(totals), siteErrorsPartial=True)
    observed = {zone: next(iter(counts)) for zone, counts in remaining.items() if len(counts) == 1}
    if observed:
        stats["detailsNotInspectedByZone"] = observed
