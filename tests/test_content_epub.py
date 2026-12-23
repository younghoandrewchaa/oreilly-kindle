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
    def test_broken_optional_cover_does_not_leave_missing_assets(self):
        client = FixtureClient()
        book = fixture_book()
        book.cover_url = BASE + 'broken.svg'
        client.data[book.cover_url] = b'<svg xmlns="http://www.w3.org/2000/svg"><image href="missing.png"/></svg>'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(book, client, root/'content', lambda _: None)
            self.assertEqual(prepared.cover, 'assets/cover.svg')
            write_epub(prepared, root/'book.epub')
            validate_epub(root/'book.epub')

    def test_missing_cover_gets_packaged_title_art(self):
        book = fixture_book()
        book.cover_url = None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(book, FixtureClient(), root/'content', lambda _: None)
            self.assertTrue(prepared.cover)
            write_epub(prepared, root/'book.epub')
            validate_epub(root/'book.epub')
            with zipfile.ZipFile(root/'book.epub') as archive:
                self.assertIn(b'cover-image', archive.read('OEBPS/content.opf'))
                self.assertEqual(' '.join(ET.fromstring(archive.read('OEBPS/' + prepared.cover)).itertext()), book.title)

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
                self.assertIn('</code>\n\n    <code>return sum(prices)', one)
                nav = archive.read('OEBPS/nav.xhtml').decode()
                self.assertIn('chapter-0002.xhtml#note', nav)
                package = ET.fromstring(archive.read('OEBPS/content.opf'))
                ns = {'o':'http://www.idpf.org/2007/opf'}
                ids = [e.attrib['idref'] for e in package.findall('o:spine/o:itemref',ns)]
                self.assertEqual(ids, ['cover','chapter-0001','chapter-0002'])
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

    def test_blank_chunk_is_left_out_and_links_go_to_next_chapter(self):
        # Pragmatic Bookshelf books split parts into files; a part's tail can be an empty marker file.
        blank = b'<div id="sbo-rt-content"><br class="pp-chunk end-of-part">\n\n\n</div>'
        client = FixtureClient()
        client.data[BASE + 'blank.html'] = blank
        book = fixture_book()
        book.chapters.insert(1, Chapter('blank.html', 'End of part one', BASE + 'blank.html'))
        book.toc.append({'title': 'End of part one', 'reference_id': 'urn:orm:book:0131177052/-/blank.html'})
        messages = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(book, client, root / 'content', messages.append)
            self.assertEqual([c.filename for c in prepared.chapters], ['chapter-0001.xhtml', 'chapter-0003.xhtml'])
            self.assertEqual(prepared.toc[-1]['href'], 'chapter-0003.xhtml')
            self.assertTrue(any('blank.html' in m for m in messages))
            write_epub(prepared, root / 'book.epub')
            validate_epub(root / 'book.epub')
        for raw in [b'<div id="sbo-rt-content"></div>', b'<html><body><br/></body></html>']:
            client = FixtureClient()
            client.data[BASE + 'one.html'] = raw
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error):
                prepare_book(fixture_book(), client, Path(tmp), lambda _: None)

    def test_blank_div_and_paragraph_front_matter_is_skipped(self):
        client = FixtureClient()
        client.data[BASE + 'f_0002.xhtml'] = b'<div id="sbo-rt-content"><div><p> &nbsp; </p></div></div>'
        book = fixture_book()
        book.chapters.insert(1, Chapter('f_0002.xhtml', 'Design It!', BASE + 'f_0002.xhtml'))
        book.toc.append({'title': 'Design It!', 'reference_id': 'urn:orm:book:0131177052/-/f_0002.xhtml'})
        client.data[BASE + 'one.html'] = b'<p><a href="f_0002.xhtml#blank">Next</a></p>'
        messages = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(book, client, root / 'content', messages.append)
            self.assertEqual([c.filename for c in prepared.chapters], ['chapter-0001.xhtml', 'chapter-0003.xhtml'])
            self.assertEqual(prepared.toc[-1]['href'], 'chapter-0003.xhtml')
            self.assertIn('href="chapter-0003.xhtml"', (root / 'content/chapter-0001.xhtml').read_text())
            self.assertTrue(any('Skipping' in m and 'f_0002.xhtml' in m for m in messages))
            write_epub(prepared, root / 'book.epub')
            validate_epub(root / 'book.epub')

    def test_unreadable_chapter_error_identifies_file_and_structure(self):
        client = FixtureClient()
        client.data[BASE + 'two.html'] = b'<div id="sbo-rt-content"><table data-private="SECRET"><tr><td></td></tr></table></div>'
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error) as raised:
            prepare_book(fixture_book(), client, Path(tmp), lambda _: None)
        message = str(raised.exception)
        self.assertIn('two.html', message)
        self.assertIn('sbo-rt-content', message)
        for tag in ('table', 'tr', 'td'):
            self.assertIn(tag, message)
        self.assertNotIn('SECRET', message)

    def test_blank_page_with_potential_visual_content_is_not_skipped(self):
        for styled, images in [(True, []), (False, [BASE + 'images/diagram.svg'])]:
            client = FixtureClient()
            style = ' style="background-image:url(images/diagram.svg)"' if styled else ''
            client.data[BASE + 'one.html'] = f'<div id="sbo-rt-content"><div{style}><p></p></div></div>'.encode()
            book = fixture_book()
            book.chapters[0].images = images
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error):
                prepare_book(book, client, Path(tmp), lambda _: None)

    def test_empty_stylesheet_is_kept_but_empty_image_stops_export(self):
        client = FixtureClient()
        client.data[BASE+'styles/local.css'] = b''
        book = fixture_book()
        book.chapters[0].stylesheets.append(BASE+'styles/local.css')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(book, client, root/'content', lambda _: None)
            write_epub(prepared, root/'book.epub')
            validate_epub(root/'book.epub')
            self.assertIn(BASE+'styles/local.css', client.calls)
        client = FixtureClient()
        client.data[BASE+'images/diagram.svg'] = b''
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error):
            prepare_book(fixture_book(), client, Path(tmp), lambda _: None)

    def test_sharper_cover_page_image_replaces_thumbnail_cover(self):
        def book_with_cover_page(page_image):
            client = FixtureClient()
            client.data[BASE+'cover.html'] = f'<html><body><div><img src="images/{page_image}.jpg" alt="Cover"/></div></body></html>'.encode()
            client.data[BASE+'images/big.jpg'] = b'\xff\xd8\xff' + b'b' * 5000
            client.data[BASE+'images/thumb.jpg'] = b'\xff\xd8\xff' + b't' * 100
            book = fixture_book()
            book.cover_url = BASE+'images/thumb.jpg'
            book.chapters.insert(0, Chapter('cover.html', 'Cover', BASE+'cover.html'))
            return book, client
        for page_image, expected in [('big', b'b'), ('thumb', b't')]:
            book, client = book_with_cover_page(page_image)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                prepared = prepare_book(book, client, root/'content', lambda _: None)
                self.assertEqual((root/'content'/prepared.cover).read_bytes()[3:4], expected)
                write_epub(prepared, root/'book.epub')
                validate_epub(root/'book.epub')

    def test_relative_footnote_missing_target_fails_validation(self):
        client = FixtureClient()
        client.data[BASE+'one.html'] = b'<html><body><p id="start"><a href="two.html#absent">broken</a></p></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prepared=prepare_book(fixture_book(), client, root/'content', lambda _: None)
            # The validator must still reject broken links introduced after preparation.
            chapter = root/'content/chapter-0001.xhtml'
            chapter.write_text(chapter.read_text().replace('href="chapter-0002.xhtml"', 'href="chapter-0002.xhtml#absent"'))
            write_epub(prepared, root/'book.epub')
            with self.assertRaises(Error) as raised:
                validate_epub(root/'book.epub')
            self.assertIn('OEBPS/chapter-0001.xhtml', str(raised.exception))
            self.assertIn('OEBPS/chapter-0002.xhtml#absent', str(raised.exception))

    def test_source_missing_anchor_falls_back_to_chapter_with_warning(self):
        client = FixtureClient()
        client.data[BASE+'one.html'] = b'<html><body><p id="start"><a href="two.html#ch13sec1lev1">Section</a><a href="two.html#note">Note</a></p></body></html>'
        warnings = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(fixture_book(), client, root/'content', warnings.append)
            text = (root/'content/chapter-0001.xhtml').read_text()
            self.assertIn('href="chapter-0002.xhtml"', text)
            self.assertIn('href="chapter-0002.xhtml#note"', text)
            self.assertTrue(any('Warning:' in message and 'ch13sec1lev1' in message and 'two.html' in message for message in warnings))
            write_epub(prepared, root/'book.epub')
            validate_epub(root/'book.epub')

    def test_source_missing_toc_anchor_falls_back_to_chapter(self):
        book = fixture_book()
        book.toc = [{'title': 'Section', 'reference_id': 'urn:orm:book:0131177052/-/two.html', 'fragment': 'absent'}]
        with tempfile.TemporaryDirectory() as tmp:
            prepared = prepare_book(book, FixtureClient(), Path(tmp), lambda _: None)
            self.assertEqual(prepared.toc[0]['href'], 'chapter-0002.xhtml')

    def test_anchor_lost_during_extraction_still_fails_validation(self):
        client = FixtureClient()
        client.data[BASE+'two.html'] = b'<html><body><a id="note"></a><div id="sbo-rt-content"><p>Chapter content</p></div></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = prepare_book(fixture_book(), client, root/'content', lambda _: None)
            write_epub(prepared, root/'book.epub')
            with self.assertRaises(Error):
                validate_epub(root/'book.epub')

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
