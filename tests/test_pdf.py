from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pypdf import PdfReader
from oreilly_kindle.content import prepare_book
from oreilly_kindle.pdf import check_pdf_support, combined_html, local_fetcher, write_pdf, validate_pdf
from oreilly_kindle.errors import Error
from test_content_epub import fixture_book, FixtureClient

class PdfTests(unittest.TestCase):
    def test_combined_anchors_and_rendered_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            book=prepare_book(fixture_book(),FixtureClient(),root/'content',lambda _:None)
            markup=combined_html(book)
            self.assertIn('id="chapter-0001--start"',markup)
            self.assertIn('id="chapter-0002--start"',markup)
            self.assertIn('href="#chapter-0002--note"',markup)
            path=root/'sample.pdf'
            write_pdf(book,path)
            validate_pdf(path)
            pdf=PdfReader(path)
            self.assertGreaterEqual(len(pdf.pages),4)
            text='\n'.join(p.extract_text() for p in pdf.pages)
            self.assertIn('return sum(prices)',text)
            self.assertIn('Introducing a seam',text)
            self.assertTrue(pdf.outline)
            self.assertAlmostEqual(float(pdf.pages[0].mediabox.width),445.039,places=1)

    def test_chapter_heading_matching_title_is_not_duplicated(self):
        from types import SimpleNamespace
        from oreilly_kindle.content import LocalChapter, PreparedBook
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            page='<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body>{}</body></html>'
            (root/'a.xhtml').write_text(page.format('<div><span/><div/><h2 id="x">Preface</h2><p>Body</p></div>'))
            (root/'b.xhtml').write_text(page.format('<h2>Series</h2><p>Body</p>'))
            source=SimpleNamespace(title='Book',authors=[],language='en')
            book=PreparedBook(source,root,[LocalChapter('a.xhtml','Preface'),LocalChapter('b.xhtml','Half Title')],{},[],None)
            markup=combined_html(book)
            self.assertIn("<span></span><div></div>",markup)
            self.assertEqual(markup.count('Preface<'),1)
            self.assertIn('<h1 id="a--x">Preface</h1>',markup)
            self.assertIn('<h1>Half Title</h1><h2>Series</h2>',markup)

    def test_renderer_rejects_network_and_files_outside_book(self):
        from weasyprint.urls import FatalURLFetchingError
        with tempfile.TemporaryDirectory() as tmp:
            fetcher=local_fetcher(Path(tmp))
            for url in ['https://example.com/image.png','file:///etc/passwd']:
                with self.assertRaises(FatalURLFetchingError): fetcher.fetch(url)

    def test_missing_pdf_extra_explains_installation(self):
        import builtins
        real_import=builtins.__import__
        def missing(name,*args,**kwargs):
            if name=='weasyprint': raise ImportError('missing')
            return real_import(name,*args,**kwargs)
        with patch('builtins.__import__',side_effect=missing), self.assertRaisesRegex(Error,'pdf'):
            check_pdf_support()
