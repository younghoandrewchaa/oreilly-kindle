from pathlib import Path
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from oreilly_kindle.models import Book, Chapter
from oreilly_kindle.content import prepare_book
from oreilly_kindle.epub import write_epub, validate_epub
from oreilly_kindle.errors import Error

FIX = Path(__file__).parent / 'fixtures/book'
BASE = 'https://learning.oreilly.com/books/'

class FixtureClient:
    def __init__(self):
        self.calls = []
        self.data = {BASE + name: (FIX / file).read_bytes() for name, file in [
            ('one.html','one.html'), ('two.html','two.html'), ('styles/main.css','main.css'), ('styles/nested.css','nested.css'),
            ('images/diagram.svg','diagram.svg'), ('other/diagram.svg','diagram.svg')]}
    def get_bytes(self, url):
        self.calls.append(url)
        if url not in self.data: raise Error('Missing fixture resource')
        return self.data[url]

def fixture_book():
    return Book('0131177052', 'Working Effectively & Safely', ['A. Writer'], 'en', BASE + 'images/diagram.svg',
        [Chapter('one.html','Making legacy code testable',BASE + 'one.html'), Chapter('two.html','Introducing a seam',BASE + 'two.html')],
        [{'title':'Part One', 'reference_id':'urn:orm:book:0131177052/-/one.html', 'children':[{'title':'A note','reference_id':'urn:orm:book:0131177052/-/two.html#note'}]}])

class ContentTests(unittest.TestCase):
    def test_complete_epub_has_local_links_and_ordered_spine(self):
        client = FixtureClient()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(fixture_book(), client, root / 'content', lambda _: None)
            epub = root / 'book.epub'
            write_epub(prepared, epub)
            validate_epub(epub)
            with zipfile.ZipFile(epub) as archive:
                self.assertEqual(archive.namelist()[0], 'mimetype')
                self.assertEqual(archive.getinfo('mimetype').compress_type, zipfile.ZIP_STORED)
                self.assertEqual(archive.read('mimetype'), b'application/epub+zip')
                one = archive.read('OEBPS/chapter-0001.xhtml').decode()
                self.assertIn('chapter-0002.xhtml#note', one)
                self.assertNotIn('<script', one)
                self.assertIn('    return sum(prices)', one)
                nav = archive.read('OEBPS/nav.xhtml').decode()
                self.assertIn('chapter-0002.xhtml#note', nav)
                package = ET.fromstring(archive.read('OEBPS/content.opf'))
                ns = {'o':'http://www.idpf.org/2007/opf'}
                ids = [e.attrib['idref'] for e in package.findall('o:spine/o:itemref',ns)]
                self.assertEqual(ids, ['chapter-0001','chapter-0002'])
                assets = [name for name in archive.namelist() if name.endswith('.svg')]
                self.assertEqual(len(assets), 2)
            self.assertEqual(client.calls.count(BASE + 'styles/main.css'), 1)
            self.assertEqual(client.calls.count(BASE + 'styles/nested.css'), 1)

    def test_missing_assets_and_empty_chapter_stop_export(self):
        for target in [BASE + 'images/diagram.svg', BASE + 'one.html']:
            client = FixtureClient()
            if target.endswith('.html'): client.data[target] = b''
            else: client.data.pop(target)
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error):
                prepare_book(fixture_book(), client, Path(tmp), lambda _: None)

    def test_relative_footnote_missing_target_fails_validation(self):
        client = FixtureClient()
        client.data[BASE+'one.html'] = b'<html><body><p><a href="two.html#absent">broken</a></p></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prepared=prepare_book(fixture_book(), client, root/'content', lambda _: None)
            write_epub(prepared, root/'book.epub')
            with self.assertRaises(Error): validate_epub(root/'book.epub')

    def test_css_data_urls_and_font_references_are_preserved_locally(self):
        client = FixtureClient()
        client.data[BASE+'styles/main.css'] = b'@font-face {font-family: Test; src: url("../fonts/test.woff2");} p {background:url(data:image/png;base64,AA==)}'
        client.data[BASE+'fonts/test.woff2'] = b'fake-font-for-rewrite-test'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prepared=prepare_book(fixture_book(),client,root/'content',lambda _:None)
            write_epub(prepared,root/'book.epub')
            validate_epub(root/'book.epub')
            with zipfile.ZipFile(root/'book.epub') as z:
                self.assertTrue(any(n.endswith('.woff2') for n in z.namelist()))
                css=''.join(z.read(n).decode() for n in z.namelist() if n.endswith('.css'))
                self.assertIn('data:image/png;base64,AA==',css)
                self.assertNotIn('../fonts/test.woff2',css)
