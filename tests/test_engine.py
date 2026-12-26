import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.db import RadarDB
from app.geo import resolve_location
from app.ingest import ingest_candidates, parse_alert_blob
from app.scorer import normalize_price_pcm, score_listing


class HackneyRadarTests(unittest.TestCase):
    def test_weekly_price_conversion(self):
        pcm, was_weekly = normalize_price_pcm(320, "£320 pw")
        self.assertTrue(was_weekly)
        self.assertEqual(pcm, 1387)

    def test_ring_priority_favors_hackney(self):
        core = resolve_location(area_text="Lower Clapton", postcode="E5")
        ring1 = resolve_location(area_text="Leyton", postcode="E10")
        ring2 = resolve_location(area_text="Walthamstow", postcode="E17")
        self.assertEqual(core["ring"], 0)
        self.assertEqual(ring1["ring"], 1)
        self.assertEqual(ring2["ring"], 2)
        self.assertGreater(core["location_score"], ring1["location_score"])
        self.assertGreater(ring1["location_score"], ring2["location_score"])

    def test_charm_1bed_in_hackney_is_important(self):
        res = score_listing({
            "title": "Victorian 1-Bed Flat with Bay Window & Private Garden",
            "portal": "OpenRent",
            "price_pcm": 1390,
            "area": "Stoke Newington",
            "postcode": "N16",
            "description": "High ceilings, wooden floors, sash windows, quiet tree-lined street, private garden.",
        })
        self.assertFalse(res["is_rejected"])
        self.assertTrue(res["is_important"])
        self.assertEqual(res["ring"], 0)
        self.assertEqual(res["property_type"], "1-bed")
        self.assertGreaterEqual(res["total_score"], 8.5)

    def test_junk_house_share_rejected(self):
        res = score_listing({
            "title": "Bright Studio Room in Hackney House Share",
            "portal": "SpareRoom",
            "price_pcm": 1100,
            "area": "Dalston",
            "postcode": "E8",
            "description": "Double room with shared kitchen and communal bathroom.",
        })
        self.assertTrue(res["is_rejected"])
        self.assertFalse(res["is_important"])

    def test_over_budget_rejected_and_negotiable_tagged(self):
        neg = score_listing({
            "title": "1-Bed Flat near Victoria Park",
            "price_pcm": 1460,
            "area": "Bow",
            "postcode": "E3",
            "description": "Period conversion with wooden floors and balcony.",
        })
        self.assertFalse(neg["is_rejected"])
        self.assertTrue(neg["negotiable"])

        too_high = score_listing({
            "title": "1-Bed Flat in Dalston",
            "price_pcm": 1650,
            "area": "Dalston",
            "postcode": "E8",
            "description": "Period conversion.",
        })
        self.assertTrue(too_high["is_rejected"])

    def test_paste_parser_and_db_dedup(self):
        blob = """
        New property alert from OpenRent!
        1-Bed Victorian Conversion with High Ceilings & Private Garden in Leyton E10
        £1,350 pcm — Bright period flat with wooden floors, bay window and quiet tree-lined street.
        https://www.openrent.co.uk/property-to-rent/london/1-bed-flat-leyton/2199999
        """
        cands = parse_alert_blob(blob, subject="OpenRent Alert: Leyton E10")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["portal"], "OpenRent")

        with tempfile.TemporaryDirectory() as td:
            db = RadarDB(os.path.join(td, "test.db"))
            first = ingest_candidates(db, cands, source="paste")
            second = ingest_candidates(db, cands, source="paste")
            self.assertEqual(first["added"], 1)
            self.assertEqual(second["added"], 0)
            self.assertEqual(first["important_found"], 1)

    def test_description_name_drop_does_not_override_title_area(self):
        loc = resolve_location(
            area_text="",
            postcode="E17",
            title="Spacious 1-Bed Flat in Walthamstow",
            description="Only 10 minutes direct train to Hackney Downs and Stoke Newington!",
        )
        self.assertEqual(loc["area"], "Walthamstow")
        self.assertEqual(loc["ring"], 2)


if __name__ == "__main__":
    unittest.main()
