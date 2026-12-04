"""Access policies for the community edition. Recognition of a URL is independent of permission to fetch it."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class AccessPolicy:
    mode: Literal["public_facts", "manual", "nonprofit"]
    terms_url: str | None
    reason: str
    api_url: str | None = None


_UNREVIEWED = AccessPolicy("manual", None, "Aucun accès automatique documenté pour cet éditeur.")
_FACTS = "Lecture de faits pour la recherche personnelle, sous réserve des règles de la page."
_CONSENT = "L’éditeur réserve l’exploitation de sa base à son accord préalable."
_PERMISSION = "Les conditions de l’éditeur réservent la reprise de son contenu ou de ses données."
_POLICIES = {
    "leboncoin.fr": AccessPolicy("manual", "https://www.leboncoin.fr/dc/cgu",
                                 "L’article 10 soumet la collecte automatisée à un accord préalable."),
    "seloger.com": AccessPolicy("manual", "https://www.seloger.com/Conditions_Generales_d_Utilisation.html",
                                "Les CGU prévoient une opposition à l’extraction automatisée."),
    "lesiteimmo.com": AccessPolicy("manual", "https://www.lesiteimmo.com/cgu-politique-de-confidentialite-cookies",
                                   "L’accès du site est prévu pour la visualisation personnelle. L’API nécessite un abonnement.",
                                   "https://api.lesiteimmo.com/doc"),
    "orpi.com": AccessPolicy("manual", "https://www.orpi.com/informations-legales/", _PERMISSION),
    "century21.fr": AccessPolicy("manual", "https://www.century21.fr/fiches/mentions/", _PERMISSION),
    "laforet.com": AccessPolicy("manual", "https://www.laforet.com/mentions-legales", _CONSENT),
    "citya.com": AccessPolicy("manual", "https://www.citya.com/conditions-generales-utilisation", _PERMISSION),
    "idealista.fr": AccessPolicy("manual", None, "L’accès à la Search API suppose une demande acceptée par l’éditeur.",
                                 "https://developers.idealista.com/access-request"),
    "fides-immobilier.com": AccessPolicy("public_facts", "https://www.fides-immobilier.com/mentions-legales/", _FACTS),
    "trouverunlogement.lescrous.fr": AccessPolicy(
        "nonprofit", "https://trouverunlogement.lescrous.fr/pages/mentions-legales",
        "Reproduction non lucrative avec source et date de consultation, hors iconographie."),
}

# Each linked notice reserves exploitation of the underlying database.
for _domain in (
    "consult-meridional.com", "agencejoly.com", "sixfoursimmo.fr", "jcgimmo.com",
    "victoria-immobilier.com", "sudprodimmo.com", "agencedesilesdhyeres.fr",
    "lesagencesboyer.fr", "immo-center.fr",
):
    _POLICIES[_domain] = AccessPolicy("manual", f"https://www.{_domain}/mentions-legales", _CONSENT)
for _domain in ("agenceduvieuxportstcyr.com", "logiservice.immo"):
    _POLICIES[_domain] = AccessPolicy("manual", f"https://www.{_domain}/i/redac/legals", _CONSENT)

# These notices reserve reproduction of editorial works. The reader extracts facts,
# does not mirror descriptions or images, and still evaluates robots on every path.
for _domain, _url in {
    "beausset-immo.com": "https://beausset-immo.com/mentions-legales/",
    "miralles-immo.fr": "https://www.miralles-immo.fr/fr/mentions.htm",
    "acorimmo.fr": "https://www.acorimmo.fr/fr/mentions.htm",
    "immobiliereducapbrun.fr": "https://www.immobiliereducapbrun.fr/fr/mentions.htm",
    "agence-aid.fr": "https://www.agence-aid.fr/fr/mentions.htm",
    "dufour.immo": "https://www.dufour.immo/page/mentions-legales-fr_20.htm",
    "fnaim-var.com": "https://www.fnaim-var.com/mentions-legales/",
    "ladresse.com": "https://www.ladresse.com/mentions-legales",
}.items():
    _POLICIES[_domain] = AccessPolicy("public_facts", _url, _FACTS)


def access_for(domain: str) -> AccessPolicy:
    """Supply the domain on the Publisher record, not a user-provided hostname."""
    return _POLICIES.get(domain, _UNREVIEWED)
