import json
import unittest

from radar.discover import parse_listing
from radar.pipeline import fresh_facts


URL = "https://www.orpi.com/annonce-location-appartement-hyeres-test/"
OTHER_URL = "https://www.orpi.com/annonce-location-appartement-hyeres-autre-test/"


def markup(data):
    return '<script type="application/ld+json">' + json.dumps(data) + '</script>'


class LeaseSourceTests(unittest.TestCase):
    def test_scoped_text_keeps_visible_end_date_and_excludes_agency_services_and_suggestions(self):
        html = """
        <meta property="og:description" content="Agence de location à l'année.">
        <nav>Location de vacances</nav>
        <main><h1>Appartement à louer à Hyères</h1>
          <div class="top-menu">Location touristique</div>
          <p>Deux chambres, 740 € CC. Disponible du 1er septembre au 15 juin.</p>
          <aside>Location à la nuitée</aside>
          <div class="related-listings">Bail étudiant</div>
          <h2>Biens similaires</h2><p>Location longue durée à La Crau.</p>
        </main><div>Notre agence de gestion de locations saisonnières.</div>"""
        row = parse_listing(URL, html)
        self.assertEqual(row["outcome"], "active")
        self.assertIn("Disponible du 1er septembre au 15 juin", row["leaseText"])
        for unrelated in ("location à l'année", "touristique", "nuitée", "étudiant", "longue durée", "saisonnières"):
            self.assertNotIn(unrelated, row["leaseText"])

    def test_jsonld_prefers_current_ad_and_ignores_related_lists_even_with_one_entry(self):
        listing = {"@type": "Apartment", "url": URL, "description": "Location à l’année."}
        other = {"@type": "Apartment", "url": OTHER_URL, "description": "Bail mobilité à Toulon."}
        recommendations = {"@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "item": {"@type": "Apartment", "description": "Location saisonnière."}}]}
        html = '<h1>Appartement à louer à Hyères</h1><p>Deux chambres et un balcon. 730 € CC.</p>'
        row = parse_listing(URL, markup({"@graph": [recommendations, other, listing]}) + html)
        self.assertIn("Location à l’année", row["leaseText"])
        self.assertNotIn("saisonnière", row["leaseText"])
        self.assertNotIn("mobilité", row["leaseText"])
        row = parse_listing(URL, markup(recommendations) + html)
        self.assertNotIn("saisonnière", row["leaseText"])

    def test_main_heading_dates_and_ad_text_survive_old_summary_limit(self):
        html = '<h1>Appartement à Hyères</h1><main><p>Deux chambres, 750 € CC.</p>'
        html += "<p>" + "Grand séjour avec balcon. " * 250 + "</p>"
        html += "<dl><dt>Disponible à partir du</dt><dd>01/02/2027</dd></dl>"
        html += "<p>Bail mobilité de dix mois.</p></main>"
        row = parse_listing(URL, html)
        self.assertNotIn("Bail mobilité", row["text"])
        self.assertIn("Appartement à Hyères", row["leaseText"])
        self.assertIn("Disponible à partir du 01/02/2027", row["leaseText"])
        self.assertIn("Bail mobilité de dix mois.", row["leaseText"])

    def test_publication_date_and_sitewide_description_are_not_availability(self):
        html = markup({"@type": "Apartment", "datePublished": "2027-01-08", "offers": {
            "@type": "Offer", "validThrough": "2027-12-31"}})
        html += '<meta name="description" content="Notre agence propose la location à l’année.">'
        html += '<h1>Appartement à Hyères</h1><p>Deux chambres et un balcon. Loyer 735 € CC.</p>'
        row = parse_listing(URL, html)
        self.assertNotIn("2027", row["leaseText"])
        self.assertNotIn("à l’année", row["leaseText"])
        self.assertNotIn("leasePeriod", fresh_facts(row))
        self.assertNotIn("availableFrom", fresh_facts(row))

    def test_published_terms_reach_pipeline_and_date_is_independent_of_duration(self):
        examples = (
            ("Bail meublé courte durée : de septembre à juin.", "temporary", None),
            ("Disponible à compter du 1er décembre 2026. À louer à l’année.", "annual", "2026-12-01"),
            ("Disponible à partir du 05/01/2027.", None, "2027-01-05"),
        )
        for wording, period, move_in in examples:
            with self.subTest(wording=wording):
                html = "<h1>Appartement à louer à Hyères</h1><p>Deux chambres, 740 € CC.</p>"
                html += f"<p>{wording}</p><aside>Location à la semaine et bail mobilité.</aside>"
                facts = fresh_facts(parse_listing(URL, html))
                self.assertEqual(facts.get("leasePeriod"), period)
                self.assertEqual(facts.get("availableFrom"), move_in)


if __name__ == "__main__":
    unittest.main()
