from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from oreilly_kindle.content import LocalChapter, PreparedBook, xhtml
from oreilly_kindle.epub import write_epub, validate_epub
from test_content_epub import fixture_book
from test_content_epub import FixtureClient
from oreilly_kindle.content import prepare_book


class FixedLayoutTests(unittest.TestCase):
    def test_inline_page_dimensions_are_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'page.xhtml').write_text(xhtml('Inline page',
                '<div id="sbo-rt-content"><div id="pdf-main"><div class="pf w1 h1">Page text</div></div></div>',
                '<style>.w1{width:400px}.h1{height:600px}</style>'))
            book = PreparedBook(fixture_book(), root, [LocalChapter('page.xhtml', 'Inline page')], {}, [], None)
            write_epub(book, root / 'inline.epub')
            validate_epub(root / 'inline.epub')
            with zipfile.ZipFile(root / 'inline.epub') as archive:
                page = ET.fromstring(archive.read('OEBPS/page-page-0001.xhtml'))
                self.assertEqual(page.find('{*}head/{*}meta[@name="viewport"]').get('content'), 'width=400, height=600')

    def test_ordinary_chapter_files_are_packaged_without_layout_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = prepare_book(fixture_book(), FixtureClient(), root / 'content', lambda _: None)
            originals = {chapter.filename: (book.root / chapter.filename).read_bytes() for chapter in book.chapters}
            write_epub(book, root / 'ordinary.epub')
            with zipfile.ZipFile(root / 'ordinary.epub') as archive:
                for filename, original in originals.items():
                    self.assertEqual(archive.read('OEBPS/' + filename), original)
                package = ET.fromstring(archive.read('OEBPS/content.opf'))
                self.assertIsNone(package.find('{*}metadata/{*}meta[@property="rendition:layout"]'))

    def test_pdf_pages_have_viewports_and_links_follow_split_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'assets').mkdir()
            (root / 'assets/pages.css').write_text(
                '#sbo-rt-content .w2{width:518.74px}.h2{height:666.142px}'
                '@media print{.w2{width:1000pt}.h2{height:2000pt}}')
            (root / 'chapter-0001.xhtml').write_text(xhtml('Korean book', '''
                <div id="sbo-rt-content"><div id="pdf-main">
                <div class="pdf-page"><div class="pf w2 h2" id="page1"><p>First page <a href="#note">Note</a></p></div></div>
                <div class="pdf-page"><div class="pf w2 h2" id="page2"><p id="note">Second page</p></div></div>
                </div></div>''', '<link rel="stylesheet" href="assets/pages.css"/>'))
            (root / 'chapter-0002.xhtml').write_text(xhtml('Normal chapter', '<p><a href="chapter-0001.xhtml#note">Read note</a></p>'))
            book = PreparedBook(fixture_book(), root,
                [LocalChapter('chapter-0001.xhtml', 'Korean book'), LocalChapter('chapter-0002.xhtml', 'Normal chapter')],
                {'assets/pages.css': 'text/css'},
                [{'title': 'Note', 'href': 'chapter-0001.xhtml#note', 'children': []}], None)
            write_epub(book, root / 'book.epub')
            validate_epub(root / 'book.epub')
            with zipfile.ZipFile(root / 'book.epub') as archive:
                package = ET.fromstring(archive.read('OEBPS/content.opf'))
                items = {item.get('id'): item for item in package.findall('{*}manifest/{*}item')}
                spine = package.findall('{*}spine/{*}itemref')
                self.assertEqual(len(spine), 3)
                names = [items[ref.get('idref')].get('href') for ref in spine]
                for ref, name in zip(spine[:2], names[:2]):
                    self.assertIn('rendition:layout-pre-paginated', ref.get('properties', ''))
                    page = ET.fromstring(archive.read('OEBPS/' + name))
                    self.assertEqual(page.find('{*}head/{*}meta[@name="viewport"]').get('content'), 'width=518.74, height=666.142')
                first = archive.read('OEBPS/' + names[0]).decode()
                self.assertIn('First page', first)
                self.assertNotIn('Second page', first)
                expected_link = names[1] + '#note'
                self.assertIn(expected_link, first)
                self.assertIn(expected_link, archive.read('OEBPS/' + names[2]).decode())
                self.assertIn(expected_link, archive.read('OEBPS/nav.xhtml').decode())
                self.assertEqual(len(book.chapters), 2)  # PDF export still receives the original chapters.
