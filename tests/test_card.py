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
