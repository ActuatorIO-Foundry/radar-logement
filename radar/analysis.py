"""Deterministic scoring and estimated monthly outlay for one listing and one profile."""
from __future__ import annotations

import math

from . import lease, preferences


def number(value):
    return type(value) in (int, float) and abs(value) <= 10**15 and math.isfinite(value)


def monthly_cost(row: dict, listed: float | None, basis: str | None, criteria: dict) -> dict:
    """A CC quote already includes charges. Only known components enter a complete estimate."""
    quoted = listed if number(listed) and listed > 0 else None
    charges = row.get("charges")
    charges = charges if number(charges) and charges >= 0 else None
    rent = quoted if basis == "HC" else None
    housing = quoted if basis == "CC" else None
    if basis == "CC" and housing is not None and charges is not None:
        if charges <= housing:
            rent = round(housing - charges, 2)
        else:
            charges = None
    if rent is not None and basis == "HC" and charges is not None:
        housing = round(rent + charges, 2)
    parking = 0
    if preferences.parking_required(criteria) and row.get("parkingIncluded") is not True:
        extra = row.get("garageExtra")
        parking = extra if number(extra) and extra >= 0 else None
    aid = criteria["monthlyAid"]
    personal_travel = row.get("monthlyTravel")
    travel = personal_travel if number(personal_travel) and personal_travel >= 0 else criteria["monthlyTravel"]
    missing = [label for value, label in ((housing, "loyer charges comprises"), (parking, "stationnement"),
                                          (aid, "aides estimées"), (travel, "déplacements mensuels")) if value is None]
    total = None if missing else round(max(0, housing + parking - aid) + travel, 2)
    return dict(rent=rent, charges=charges, housing=housing, parking=parking, aid=aid,
                travel=travel, total=total, missing=missing)


def score_weights(custom: dict | None, requirements: int, preferences_count: int) -> dict[str, int]:
    preference_share = 15 if preferences_count else 0
    budget_share = 30 if requirements else 100 - preference_share
    weights = {"budget": budget_share}
    if requirements:
        weights["requirements"] = 100 - budget_share - preference_share
    if preferences_count:
        weights["preferences"] = preference_share
    if custom is None:
        return weights
    # Redistribute unselected categories proportionally. Largest remainders sum to exactly 100.
    total = sum(custom[key] for key in weights)
    portions = {key: divmod(100 * custom[key], total) for key in weights}
    result = {key: whole for key, (whole, _) in portions.items()}
    ranked = sorted(portions, key=lambda key: portions[key][1], reverse=True)
    for key in ranked[:100 - sum(result.values())]:
        result[key] += 1
    return result


def assess_listing(row: dict, settings: dict) -> dict:
    """Résultat reproductible à partir des faits de la fiche et du profil courant."""
    criteria = preferences.validate(settings.get("criteria", {}))
    listed = row.get("listedPrice")
    if not number(listed):
        listed = row.get("price")
        # Les anciens suivis live ne distinguaient pas toujours le prix affiché du total avec garage.
        extra = row.get("garageExtra")
        if (row.get("origin") == "live" and row.get("scoreMode") != "profile" and row.get("parkingIncluded") is False
                and number(listed) and number(extra) and 0 <= extra < listed):
            listed = round(listed - extra, 2)
    basis = row.get("priceBasis") or row.get("price_basis")
    bill = monthly_cost(row, listed, basis, criteria)
    total = bill["housing"]
    if total is not None and preferences.parking_required(criteria):
        if bill["parking"] is not None:
            total = round(total + bill["parking"], 2)
        else:
            total = None
    prices = dict(price=total, listedPrice=listed, priceBasis=basis)
    layout = preferences.layout_fields(row)
    terms = lease.listing_facts(row)
    match = preferences.evaluate({**row, **layout, **prices, **terms, "monthlyCost": bill}, settings)
    budget = match["budget"]
    requirements = match["requirementCount"]
    wanted = len(match["preferences"])
    weights = score_weights(criteria["rankingWeights"], requirements, wanted)
    budget_weight = weights["budget"]
    details = {}
    def give(key, points, maximum, evidence):
        details[key] = dict(points=points, max=maximum, evidence=evidence)

    target = settings.get("budgetTarget")
    limit = settings.get("budgetMax")
    budget_points = 0
    if budget["result"] is True:
        budget_points = budget_weight
        if number(target) and number(limit) and limit > target and total > target:
            # Du budget cible au plafond, la composante décroît jusqu'à la moitié.
            budget_points = round(budget_weight * (1 - 0.5 * (total - target) / (limit - target)))
    give("budget", budget_points, budget_weight, budget["label"])
    if requirements:
        weight = weights["requirements"]
        hits = len(match["matched"]) - int(budget["result"] is True)
        give("requirements", round(weight * hits / requirements), weight,
             f"{hits} exigence(s) documentée(s) sur {requirements}, hors budget.")
    if wanted:
        preference_weight = weights["preferences"]
        hits = match["preferenceHits"]
        give("preferences", round(preference_weight * hits / wanted), preference_weight,
             f"{hits} préférence(s) documentée(s) sur {wanted}.")
    coverage = (len(match["matched"]) + len(match["conflicts"]) + match["preferenceKnown"]) / (1 + requirements + wanted)
    confidence = "high" if coverage == 1 else "medium" if coverage >= 0.5 else "low"
    status = match["status"]
    if row.get("verification") == "unavailable":
        status, confidence = "unavailable", "low"
    elif row.get("origin") == "live" and row.get("verification") in ("unverified", "blocked"):
        # A failed refresh cannot turn a previously documented short lease into an annual lead.
        status, confidence = ("excluded" if match["leaseConflict"] else "review"), "low"
    return dict(**prices, **layout, **terms, monthlyCost=bill, match=match, status=status, score=sum(v["points"] for v in details.values()),
                scoreDetails=details, scoreWeights={k: v["max"] for k, v in details.items()},
                scoreBreakdown={k: v["points"] for k, v in details.items()}, scoreMode="profile",
                confidence=confidence)
