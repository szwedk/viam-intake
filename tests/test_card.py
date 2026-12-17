import hashlib
import re
import unittest
from html.parser import HTMLParser

import segno

from card import render


class Document(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.tags = []
        self.text = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class SetupCardTests(unittest.TestCase):
    def test_previously_issued_card_matches_receipt_byte_for_byte(self):
        # Captured with the pinned Segno version before introducing the Viam card.
        page = render("H2 Plus", "H2A123", "RoboStore-H2Plus-ABCDEF01", "ExampleOnly123456")
        self.assertEqual(hashlib.sha256(page.encode()).hexdigest(),
                         "f80221071390b3620c3b8cd8a7d4e6713bbf4b5eb38e0069df71cb6fcd7c8b46")

    def test_viam_card_guides_the_first_claim_and_qr_only_joins_the_hotspot(self):
        ssid = "viam-setup-h2plus-abcdef012345"
        password = "A" * 18
        page = render("H2 Plus", "H2A123", ssid, password)
        self.assertNotIn("RoboStore", "".join(Document(page).text))
        self.assertNotIn("Sample only", page)
        self.assertIn("Never enter your Viam account password in Device Config", page)
        steps = [page.index(label) for label in (
            "app.viam.com", "create your own account", "Add machine", "Machine cloud credentials",
            "Join the robot", "Scan to join", "Smart Machine Setup", "http://viam.setup/",
            "http://10.42.0.1/", "home Wi-Fi", "Device Config", "Save", "Live"
        )]
        self.assertEqual(steps, sorted(steps))
        self.assertEqual(re.findall(r"<dd>([^<]*)</dd>", page), [ssid, password])
        expected = segno.make_qr(f"WIFI:T:WPA;S:{ssid};P:{password};;", error="q", encoding="utf-8")
        self.assertIn(expected.svg_inline(omitsize=True, border=4, svgclass=None), page)
        self.assert_offline_printable(page)

    def test_viam_sample_escapes_device_labels(self):
        model = '<img src="untrusted">'
        page = render(model, "A&B", "viam-setup-demo", "sample-only", sample=True)
        self.assertIn("Sample only", page)
        self.assertIn(model, Document(page).text)
        self.assertIn("A&amp;B", page)
        self.assert_offline_printable(page)

    def test_offline_qr_matches_manual_details_and_escapes_special_characters(self):
        ssid, password = 'Robot;A:B', 'f"n&<;a\\b>'
        page = render("Unitree H2 Plus", "SAMPLE-123", ssid, password)
        doc = Document(page)
        self.assertIn(ssid, doc.text)
        self.assertIn(password, doc.text)
        expected = segno.make_qr(
            r'WIFI:T:WPA;S:Robot\;A\:B;P:f\"n&<\;a\\b>;;', error="q", encoding="utf-8"
        )
        self.assertIn(expected.svg_inline(omitsize=True, border=4, svgclass=None), page)
        self.assertNotIn("Sample only", page)

    def test_customer_claim_sequence_and_offline_content(self):
        page = render("AGIBOT", "DEMO-02", "Sample-Setup", "only-for-demo")
        positions = [page.index(label) for label in (
            "create your own account", "Machine cloud credentials", "Join the robot",
            "http://viam.setup/", "Device Config", "Save", "Live", "Keep this card private"
        )]
        self.assertEqual(positions, sorted(positions))
        self.assert_offline_printable(page)

    def assert_offline_printable(self, page):
        doc = Document(page)
        self.assertEqual(sum(tag == "svg" for tag, _ in doc.tags), 1)
        for tag, attrs in doc.tags:
            self.assertNotIn(tag, ("script", "link", "iframe", "form", "img"))
            self.assertNotIn("src", attrs)
            if "href" in attrs:
                self.assertEqual(tag, "a")
                self.assertIn(attrs["href"], {
                    "https://app.viam.com/", "https://app.viam.com/fleet/machines",
                    "http://viam.setup/", "http://10.42.0.1/"
                })
        self.assertNotIn("url(", page)
        self.assertIn("@media print", page)

    def test_untrusted_labels_are_text(self):
        value = '<script>alert("test")</script>&'
        doc = Document(render(value, value, value, value))
        self.assertEqual(doc.text.count(value), 3)
        self.assertTrue(any(t.endswith(value) for t in doc.text if t.startswith("Unit ID")))
        self.assertFalse(any(tag == "script" for tag, _ in doc.tags))

    def test_example_is_explicitly_fictional(self):
        html = render("Sample", "DEMO-0001", "Example", "fictional", sample=True)
        self.assertIn("Sample only", html)
        self.assertIn("DEMO-0001", html)
        self.assertIn("fictional", html)


if __name__ == "__main__":
    unittest.main()
