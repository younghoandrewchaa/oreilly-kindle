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
    def test_layered_cover_keeps_lettering_before_contents(self):
        from types import SimpleNamespace
        from oreilly_kindle.content import LocalChapter, PreparedBook
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'a.xhtml').write_text(
                '<html><head/><body><div id="sbo-rt-content"><div id="pdf-main">'
                '<div class="pdf-page"><div class="pf w0 h0" id="pf1">'
                '<img class="bi x0 y0" src="art.png"/><div class="t">Publisher title</div>'
                '</div></div></div></div></body></html>')
            book = PreparedBook(SimpleNamespace(title='Book', authors=[], language='en'), root,
                                [LocalChapter('a.xhtml', 'Title')], {}, [], None)
            markup = combined_html(book, page_size='400px 600px')
            front = markup.split('<section class="contents">')[0]
            self.assertIn('art.png', front)
            self.assertIn('Publisher title', front)
            self.assertEqual(markup.count('id="a--pf1"'), 1)

    def test_positioned_pages_keep_css_scope_and_dimensions(self):
        from types import SimpleNamespace
        from oreilly_kindle.content import LocalChapter, PreparedBook
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'layout.css').write_text(
                '#sbo-rt-content .w0{width:400px}#sbo-rt-content .h0{height:600px}'
                '#sbo-rt-content .pf{position:relative}#sbo-rt-content .t{position:absolute;top:20px}')
            (root/'a.xhtml').write_text(
                '<html><head><link rel="stylesheet" href="layout.css"/></head><body>'
                '<div id="sbo-rt-content"><div id="pdf-main"><div class="pdf-page">'
                '<div class="pf w0 h0"><div class="t">Hello</div>'
                '<div class="t" style="left:80px">world</div></div></div></div></div></body></html>')
            book = PreparedBook(SimpleNamespace(title='Book', authors=[], language='en'), root,
                                [LocalChapter('a.xhtml', 'Intro')], {'layout.css':'text/css'}, [], None)
            write_pdf(book, root/'book.pdf')
            pdf = PdfReader(root/'book.pdf')
            self.assertEqual(pdf.outline[-1].title, 'Intro')
            page = pdf.pages[-1]
            self.assertEqual((page.mediabox.width, page.mediabox.height), (300, 450))
            self.assertEqual(page.extract_text(extraction_mode='layout').strip().splitlines()[0].split(), ['Hello', 'world'])

    def test_combined_anchors_and_rendered_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            book=prepare_book(fixture_book(),FixtureClient(),root/'content',lambda _:None)
            markup=combined_html(book)
            self.assertIn('id="chapter-0001--start"',markup)
            self.assertIn('id="chapter-0002--start"',markup)
            self.assertIn('href="#chapter-0002--note"',markup)
            self.assertIn('</code>\n\n    <code>return sum(prices)', markup)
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

    def test_missing_pdf_dependency_explains_installation(self):
        import builtins
        real_import=builtins.__import__
        def missing(name,*args,**kwargs):
            if name=='weasyprint': raise ImportError('missing')
            return real_import(name,*args,**kwargs)
        with patch('builtins.__import__',side_effect=missing), self.assertRaisesRegex(Error,'uv sync'):
            check_pdf_support()
