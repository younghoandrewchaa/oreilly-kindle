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
    def test_fixed_pdf_keeps_svg_definition_references_valid(self):
        from bs4 import BeautifulSoup
        from oreilly_kindle.content import LocalChapter, PreparedBook, xhtml
        from oreilly_kindle.fixed_layout import epub_documents
        from oreilly_kindle.pdf import fixed_pdf_html
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.xhtml').write_text(xhtml('SVG page', '''
                <div id="sbo-rt-content"><div id="pdf-main"><div class="pf w1 h1">
                <svg xmlns="http://www.w3.org/2000/svg"><defs><clipPath id="clip"><rect width="10" height="10"/></clipPath></defs>
                <rect clip-path="url(#clip)" style="clip-path:url(#clip)" width="20" height="20"/></svg>
                </div></div></div>''', '<style>.w1{width:400px}.h1{height:600px}</style>'))
            book = PreparedBook(fixture_book(), root, [LocalChapter('page.xhtml', 'SVG page')], {}, [], None)
            markup = BeautifulSoup(fixed_pdf_html(book, epub_documents(book)[0]), 'html.parser')
            rectangle = markup.find('rect', attrs={'clip-path': True})
            self.assertEqual(rectangle['clip-path'], 'url("#page-page-0001--clip")')
            self.assertIn('url("#page-page-0001--clip")', rectangle['style'])
            self.assertIsNotNone(markup.find(id='page-page-0001--clip'))

    def test_pdf_derived_pages_preserve_each_source_page_size(self):
        from oreilly_kindle.content import LocalChapter, PreparedBook, xhtml
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'pages.css').write_text('.w1{width:400px}.h1{height:600px}.w2{width:600px}.h2{height:400px}'
                '.pf{position:relative}.t{position:absolute;left:20px;top:20px}.gap{display:inline-block;color:transparent}'
                '@media print{.w1{width:1200px}.h1{height:1800px}}')
            (root / 'pages.xhtml').write_text(xhtml('Fixed pages', '''<div id="sbo-rt-content"><div id="pdf-main">
                <div class="pdf-page"><div class="pf w1 h1"><p class="t">First fixed page<span class="gap"/> tail</p></div></div>
                <div class="pdf-page"><div class="pf w2 h2"><p class="t">Second fixed page</p></div></div>
                </div></div>''', '<link rel="stylesheet" href="pages.css"/>'))
            book = PreparedBook(fixture_book(), root, [LocalChapter('pages.xhtml', 'Fixed pages')], {'pages.css': 'text/css'}, [], None)
            from oreilly_kindle.fixed_layout import epub_documents
            from oreilly_kindle.pdf import fixed_pdf_html
            markup = fixed_pdf_html(book, epub_documents(book)[0])
            self.assertIn('<span class="gap"></span> tail', markup)
            write_pdf(book, root / 'fixed.pdf')
            validate_pdf(root / 'fixed.pdf')
            pdf = PdfReader(root / 'fixed.pdf')
            self.assertEqual(len(pdf.pages), 2)
            for page, size, text in zip(pdf.pages, [(300, 450), (450, 300)], ['First fixed page', 'Second fixed page']):
                self.assertAlmostEqual(float(page.mediabox.width), size[0], places=1)
                self.assertAlmostEqual(float(page.mediabox.height), size[1], places=1)
                self.assertIn(text, page.extract_text())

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
            (root/'a.xhtml').write_text(page.format('<div><h2 id="x">Preface</h2><p>Body</p></div>'))
            (root/'b.xhtml').write_text(page.format('<h2>Series</h2><p>Body</p>'))
            source=SimpleNamespace(title='Book',authors=[],language='en')
            book=PreparedBook(source,root,[LocalChapter('a.xhtml','Preface'),LocalChapter('b.xhtml','Half Title')],{},[],None)
            markup=combined_html(book)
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
