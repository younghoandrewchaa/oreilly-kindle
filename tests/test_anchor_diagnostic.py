import unittest

from oreilly_kindle.anchor_diagnostic import inspect_anchor


class AnchorDiagnosticTests(unittest.TestCase):
    def test_distinguishes_excluded_target_from_missing_source_target(self):
        raw = b'<html><body id="ch13sec1lev1"><div id="sbo-rt-content"><p>Text</p></div></body></html>'
        result = inspect_anchor(raw, 'ch13sec1lev1')
        self.assertTrue(result['source_target_found'])
        self.assertFalse(result['export_target_found'])

    def test_reports_legacy_anchor_and_nearby_ids_without_book_text(self):
        raw = b'<html><body><a name="ch13sec1lev1"></a><h2 id="ch13lev1sec2">Private book text</h2></body></html>'
        result = inspect_anchor(raw, 'ch13sec1lev1')
        self.assertTrue(result['export_target_found'])
        self.assertIn('ch13lev1sec2', result['nearby_targets'])
        self.assertNotIn('Private book text', str(result))
