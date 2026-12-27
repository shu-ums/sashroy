import unittest

import update_products as u

PAGE = """<h1>Click BLDC Ceiling Fan 56" (35 Watt)</h1><del>৳ 5,300</del>
<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"x","offers":{"price":"4650.00",
"availability":"https://schema.org/InStock"}}]}</script>"""


def listed(**kw):
    return {"category": "fan", "name": "x", "price": 5000, "regular": None, "available": True,
            "checked": "2026-12-26", **kw}


def seen(**kw):
    return {"name": "x", "price": 5000, "regular": None, "out": False, "text": "", **kw}


class Tests(unittest.TestCase):
    def test_parse(self):
        p = u.parse_product(PAGE)
        self.assertEqual((p["price"], p["regular"], p["out"]), (4650, 5300, False))
        self.assertEqual(u.new_product(p, "https://a/b", "LM", "2026-12-28")["watts"], 35)

    def test_classify(self):
        c = lambda t, x="": (u.classify(t, x) or {}).get("category")
        self.assertEqual(c("Gree GS-12XCOA3V 1 Ton Cosmo-Split Inverter AC"), "ac1")
        self.assertEqual(c("Midea 1.5 Ton Inverter Air Conditioner"), "ac15")
        self.assertEqual(c("Walton 217L Inverter Refrigerator"), "fridge")
        self.assertEqual(c("OSRAM 12W LED Bulb"), "led")
        self.assertIsNone(c("Gree GS-12XCOA5 1 Ton Non-Inverter AC"))
        self.assertIsNone(c("Midea 2 Ton Inverter AC"))
        self.assertIsNone(c("12W Rechargeable LED Bulb"))
        self.assertIsNone(c("Walton BLDC Ceiling Fan 56"))  # no wattage published
        self.assertEqual(c("Walton BLDC Ceiling Fan 56", "Power Consumption: 35 W"), "fan")

    def test_big_jump_needs_two_runs(self):
        p = listed()
        u.refresh(p, seen(price=2500), "2026-12-27")
        self.assertEqual(p["price"], 5000)
        u.refresh(p, seen(price=2500), "2026-12-28")
        self.assertEqual(p["price"], 2500)

    def test_out_of_stock_hides_and_returns(self):
        p = listed()
        u.refresh(p, seen(out=True), "2026-12-27")
        self.assertFalse(p["available"])
        u.refresh(p, seen(), "2026-12-28")
        self.assertTrue(p["available"])

    def test_sold_out_in_words(self):
        page = '<h1>Haier AC</h1><p>৳44,500</p><span>Stock : </span><b>Out of Stock</b>'
        self.assertTrue(u.parse_product(page)["out"])
        self.assertFalse(u.parse_product(PAGE)["out"])
        self.assertFalse(u.parse_product("<h1>AC</h1>In Stock. We will email you when it is back in stock")["out"])

    def test_missing_price_twice_hides(self):
        p = listed()
        u.refresh(p, seen(price=None), "2026-12-27")
        self.assertTrue(p["available"])
        u.refresh(p, seen(price=None), "2026-12-28")
        self.assertFalse(p["available"])
        u.refresh(p, seen(), "2026-12-29")
        self.assertTrue(p["available"])

    def test_stated_colour(self):
        if not u.photo_colour:
            self.skipTest("needs Pillow")
        self.assertEqual(u.photo_colour.from_text("Color: Off White Size: 1400mm"), "offwhite")
        self.assertIsNone(u.photo_colour.from_text("Color: White, Brown Size: 1250mm"))

    def test_unusable_price_keeps_old(self):
        p = listed()
        self.assertFalse(u.refresh(p, seen(price=1), "2026-12-27"))
        self.assertEqual((p["price"], p["checked"]), (5000, "2026-12-26"))


if __name__ == "__main__":
    unittest.main()
