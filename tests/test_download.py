import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest.mock import patch
from oreilly_kindle.download import download
from oreilly_kindle.cli import main
from oreilly_kindle.errors import Error
from test_content_epub import FixtureClient, BASE

API='https://learning.oreilly.com/api/v2'
class OfflineClient(FixtureClient):
    def __init__(self, cookies):
        super().__init__()
        self.json = {
            API+'/epubs/urn:orm:book:0131177052/': {'title':'Working Effectively', 'language':'en', 'cover_url':BASE+'images/diagram.svg'},
            API+'/search/?query=0131177052&limit=1': {'results':[{'authors':['A. Writer']}]},
            API+'/epub-chapters/?epub_identifier=urn:orm:book:0131177052': {'results':[
                {'reference_id':'urn:orm:book:0131177052/-/'+name,'title':title,'content_url':BASE+name}
                for name,title in [('one.html','Legacy code'),('two.html','A seam')]]},
            API+'/epubs/urn:orm:book:0131177052/table-of-contents/': [
                {'title':'Chapter one','reference_id':'urn:orm:book:0131177052/-/one.html'},
                {'title':'Chapter two','reference_id':'urn:orm:book:0131177052/-/two.html'}]
        }
    def get_json(self,url): return self.json[url]
    def __enter__(self): return self
    def __exit__(self,*args): pass

class DownloadTests(unittest.TestCase):
    def test_pdf_derived_choice_selects_export_and_fetches_chapters_once(self):
        for selected in ['epub', 'pdf']:
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as tmp:
                client = OfflineClient({})
                client.data[BASE + 'one.html'] = b'<div id="sbo-rt-content"><div id="pdf-main"><div class="pdf-page"><div class="pf w1 h1"><p id="start">PDF page</p></div></div></div></div>'
                client.data[BASE + 'pages.css'] = b'.w1{width:400px}.h1{height:600px}'
                rows = client.json[API + '/epub-chapters/?epub_identifier=urn:orm:book:0131177052']['results']
                rows[0]['related_assets'] = {'stylesheets': [BASE + 'pages.css']}
                client.data[BASE + 'two.html'] = b'<div id="sbo-rt-content"><div id="pdf-main"><div class="pdf-page"><div class="pf w1 h1"><p id="note">Second PDF page</p></div></div></div></div>'
                rows[1]['related_assets'] = {'stylesheets': [BASE + 'pages.css']}
                with patch('oreilly_kindle.download.Client', return_value=client):
                    paths = self.run_download(Path(tmp), choose_pdf_derived_format=lambda: selected)
                self.assertEqual(paths[0].suffix, '.' + selected)
                self.assertEqual(client.calls.count(BASE + 'one.html'), 1)
                self.assertEqual(client.calls.count(BASE + 'two.html'), 1)
                if selected == 'pdf':
                    from pypdf import PdfReader
                    pdf = PdfReader(paths[0])
                    self.assertEqual(len(pdf.pages), 2)
                    self.assertAlmostEqual(float(pdf.pages[0].mediabox.width), 300, places=1)

    def test_pdf_derived_detection_happens_before_assets_and_reuses_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = OfflineClient({})
            client.data[BASE + 'one.html'] = b'<div id="pdf-main"><div class="pf w2 h2"><p>PDF page</p></div></div>'
            def choose():
                self.assertEqual(client.calls, [BASE + 'one.html'])
                return 'pdf'
            with patch('oreilly_kindle.download.Client', return_value=client), \
                 patch('oreilly_kindle.pdf.check_pdf_support', side_effect=Error('PDF support missing')), self.assertRaisesRegex(Error, 'PDF support missing'):
                self.run_download(Path(tmp), choose_pdf_derived_format=choose)
            self.assertEqual(client.calls.count(BASE + 'one.html'), 1)

    def test_ordinary_book_does_not_offer_pdf_or_refetch_first_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = OfflineClient({})
            def choose():
                raise AssertionError('Ordinary book should not offer PDF')
            with patch('oreilly_kindle.download.Client', return_value=client):
                paths = self.run_download(Path(tmp), choose_pdf_derived_format=choose)
            self.assertEqual(paths[0].suffix, '.epub')
            self.assertEqual(client.calls.count(BASE + 'one.html'), 1)

    def run_download(self, root, **overrides):
        args=dict(jwt='SECRET',output=root/'Books with spaces',format='epub',overwrite=False,progress=lambda _:None)
        args.update(overrides)
        return download('0131177052',**args)

    def test_original_package_metadata_reaches_exported_korean_epub(self):
        client = OfflineClient({})
        meta = client.json[API + '/epubs/urn:orm:book:0131177052/']
        meta.update(title='개발자를 위한 필수 수학', language='ko')
        meta.pop('cover_url')
        files_url = API + '/epubs/urn:orm:book:0131177052/files/'
        meta['files'] = files_url
        client.json[API + '/search/?query=0131177052&limit=1'] = {'results': []}
        client.json[files_url + '?limit=1000'] = {'results': [
            {'url': files_url + 'content.opf', 'media_type': 'application/oebps-package+xml'}]}
        client.data[files_url + 'content.opf'] = '''<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <metadata><dc:creator>토머스 닐드</dc:creator><meta name="cover" content="cover"/></metadata>
          <manifest><item id="cover" href="cover.svg" media-type="image/svg+xml"/></manifest></package>'''.encode()
        client.data[files_url + 'cover.svg'] = client.data[BASE + 'images/diagram.svg']
        with tempfile.TemporaryDirectory() as tmp, patch('oreilly_kindle.download.Client', return_value=client):
            paths = self.run_download(Path(tmp))
            with zipfile.ZipFile(paths[0]) as archive:
                package = ET.fromstring(archive.read('OEBPS/content.opf'))
                self.assertEqual(package.find('{*}metadata/{http://purl.org/dc/elements/1.1/}creator').text, '토머스 닐드')
                cover = next(item for item in package.findall('{*}manifest/{*}item') if 'cover-image' in item.get('properties', '').split())
                self.assertEqual(ET.fromstring(archive.read('OEBPS/' + cover.get('href'))).tag, '{http://www.w3.org/2000/svg}svg')

    def test_export_filename_trims_trailing_underscores(self):
        for title, expected in [('Design It!', 'Design It.epub'),
                                ('Design_It!!!', 'Design_It.epub'),
                                ('!!!', 'book.epub'),
                                ('a' * 119 + '!x', 'a' * 119 + '.epub')]:
            with self.subTest(title=title), tempfile.TemporaryDirectory() as tmp:
                client = OfflineClient({})
                client.json[API + '/epubs/urn:orm:book:0131177052/']['title'] = title
                with patch('oreilly_kindle.download.Client', return_value=client):
                    paths = self.run_download(Path(tmp))
                self.assertEqual(paths[0].name, expected)

    def test_session_is_remembered_after_metadata_even_when_content_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = OfflineClient({})
            client.data[BASE + 'one.html'] = b''
            remembered = []
            with patch('oreilly_kindle.download.Client', return_value=client), self.assertRaises(Error):
                self.run_download(Path(tmp), on_authenticated=lambda: remembered.append(True))
            self.assertEqual(remembered, [True])
            remembered.clear()
            with patch('oreilly_kindle.download.Client', return_value=client), \
                 patch.object(client, 'get_json', side_effect=Error('Session rejected')), self.assertRaises(Error):
                self.run_download(Path(tmp), on_authenticated=lambda: remembered.append(True))
            self.assertEqual(remembered, [])

    def test_both_formats_fetch_chapters_once_and_default_refuses_clobber(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            client=OfflineClient({})
            with patch('oreilly_kindle.download.Client',return_value=client):
                paths=self.run_download(root,format='both')
            self.assertEqual([p.suffix for p in paths],['.epub','.pdf'])
            self.assertEqual([p.name for p in paths],['Working Effectively.epub','Working Effectively.pdf'])
            self.assertTrue(all(p.is_absolute() and p.is_file() for p in paths))
            self.assertEqual(client.calls.count(BASE+'one.html'),1)
            before=paths[0].read_bytes()
            with patch('oreilly_kindle.download.Client',OfflineClient), self.assertRaises(Error):
                self.run_download(root)
            self.assertEqual(paths[0].read_bytes(),before)
            with patch('oreilly_kindle.download.Client',OfflineClient):
                self.assertEqual(self.run_download(root,overwrite=True),[paths[0]])
            self.assertFalse(list((root/'Books with spaces').glob('.oreilly-kindle-*')))

    def test_failures_and_cancellation_leave_no_exports(self):
        for failure in [Error('chapter failed'),KeyboardInterrupt()]:
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                client=OfflineClient({})
                client.data.pop(BASE+'images/diagram.svg')
                with patch('oreilly_kindle.download.Client',return_value=client), patch.object(client,'get_bytes',side_effect=failure), self.assertRaises(type(failure)):
                    self.run_download(root)
                output=root/'Books with spaces'
                self.assertFalse(list(output.iterdir()))

    def test_pdf_missing_fails_before_client_is_created(self):
        with tempfile.TemporaryDirectory() as tmp, patch('oreilly_kindle.download.Client') as client, patch('oreilly_kindle.pdf.check_pdf_support',side_effect=Error('Install PDF support')):
            with self.assertRaises(Error): self.run_download(Path(tmp),format='pdf')
            self.assertFalse(client.called)

    def test_partial_publish_reports_exact_saved_path(self):
        import os
        real_link=os.link
        def fail_pdf(src,dst):
            if str(dst).endswith('.pdf'): raise OSError('disk failure')
            return real_link(src,dst)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch('oreilly_kindle.download.Client',OfflineClient), patch('oreilly_kindle.download.os.link',side_effect=fail_pdf), self.assertRaises(Error) as raised:
                self.run_download(root,format='both')
            saved=list((root/'Books with spaces').glob('*.epub'))
            self.assertEqual(len(saved),1)
            self.assertIn(str(saved[0].resolve()),str(raised.exception))
            self.assertFalse(list((root/'Books with spaces').glob('*.pdf')))

    def test_cli_default_success_and_error_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            args=['download','0131177052','--jwt','SECRET','--output',str(root/'Books')]
            stdout,stderr=io.StringIO(),io.StringIO()
            with patch('oreilly_kindle.download.Client',OfflineClient), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(main(args),0)
                self.assertEqual(main(args),1)
            self.assertTrue(stdout.getvalue().strip().endswith('.epub'))
            self.assertNotIn('SECRET',stdout.getvalue()+stderr.getvalue())
            self.assertNotIn('Traceback',stderr.getvalue())
