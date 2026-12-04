from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from oreilly_kindle.content import prepare_book
from oreilly_kindle.epub import write_epub,validate_epub
from oreilly_kindle.pdf import combined_html
from oreilly_kindle.errors import Error
from oreilly_kindle.transport import Client,validate_url
from test_content_epub import fixture_book,FixtureClient,BASE
from test_download import OfflineClient
from test_source_transport import Response,Session

class ReviewRegressions(unittest.TestCase):
    def test_separate_toc_fragment_reaches_epub_and_pdf(self):
        book=fixture_book()
        book.toc=[{'title':'Note','reference_id':'urn:orm:book:0131177052/-/two.html','fragment':'note'}]
        with tempfile.TemporaryDirectory() as tmp:
            prepared=prepare_book(book,FixtureClient(),Path(tmp),lambda _:None)
            self.assertEqual(prepared.toc[0]['href'],'chapter-0002.xhtml#note')
            self.assertIn('href="#chapter-0002--note"',combined_html(prepared))

    def test_srcset_only_and_picture_figures_are_localized(self):
        for markup in [
            '<img alt="chart" srcset="images/diagram.svg 1x, other/diagram.svg 2x"/>',
            '<picture><source srcset="images/diagram.svg 400w, other/diagram.svg 800w"/><img alt="chart"/></picture>']:
            client=FixtureClient();client.data[BASE+'one.html']=('<html><body><h1 id="start">Chart</h1>'+markup+'</body></html>').encode()
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                prepare_book(fixture_book(),client,root,lambda _:None)
                tree=ET.parse(root/'chapter-0001.xhtml')
                image=tree.find('.//{http://www.w3.org/1999/xhtml}img')
                self.assertTrue(image.get('src'))
                self.assertTrue((root/image.get('src')).is_file())
                self.assertNotIn('srcset',image.attrib)

    def test_protocol_relative_external_and_linked_illustration(self):
        client=FixtureClient();client.data[BASE+'one.html']=b'<html><body><h1 id="start">Links</h1><a href="//example.org/article">External</a><a href="images/diagram.svg"><img src="images/diagram.svg"/></a></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prepared=prepare_book(fixture_book(),client,root/'content',lambda _:None)
            tree=ET.parse(root/'content/chapter-0001.xhtml')
            links=tree.findall('.//{http://www.w3.org/1999/xhtml}a')
            self.assertEqual(links[0].get('href'),'https://example.org/article')
            self.assertEqual(links[1].get('href'),links[1].find('{http://www.w3.org/1999/xhtml}img').get('src'))
            write_epub(prepared,root/'test.epub');validate_epub(root/'test.epub')

    def test_body_and_named_anchors_remain_valid(self):
        for body in ['<body id="start"><p>Body target</p><a href="#start">Back</a></body>', '<body><a name="start"></a><p>Named anchor</p><a href="#start">Back</a></body>']:
            client=FixtureClient();client.data[BASE+'one.html']=('<html>'+body+'</html>').encode()
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);prepared=prepare_book(fixture_book(),client,root/'content',lambda _:None)
                write_epub(prepared,root/'book.epub');validate_epub(root/'book.epub')
                self.assertIn('id="chapter-0001--start"',combined_html(prepared))

    def test_inline_svg_keeps_namespace_and_case_sensitive_geometry(self):
        client=FixtureClient();client.data[BASE+'one.html']=b'<html><body><h1 id="start">Vector</h1><svg viewBox="0 0 100 100"><linearGradient id="gradient" gradientUnits="userSpaceOnUse"/><rect width="100" height="100"/></svg></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prepare_book(fixture_book(),client,root,lambda _:None)
            tree=ET.parse(root/'chapter-0001.xhtml')
            svg=tree.find('.//{http://www.w3.org/2000/svg}svg')
            self.assertIsNotNone(svg)
            self.assertEqual(svg.get('viewBox'),'0 0 100 100')
            gradient=svg.find('{http://www.w3.org/2000/svg}linearGradient')
            self.assertEqual(gradient.get('gradientUnits'),'userSpaceOnUse')

    def test_html_error_page_is_not_packaged_as_an_image(self):
        client=FixtureClient()
        client.data[BASE+'one.html']=b'<html><body><h1 id="start">Figure</h1><img src="images/error.png"/></body></html>'
        client.data[BASE+'images/error.png']=b'<html><body>Temporarily unavailable</body></html>'
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(Error):
            prepare_book(fixture_book(),client,Path(tmp),lambda _:None)

    def test_legitimate_captcha_discussion_is_not_a_browser_challenge(self):
        session=Session([Response(body=b'<html><body><h1>CAPTCHA implementation</h1><p>How a captcha works.</p></body></html>')])
        with patch('oreilly_kindle.transport.create_session',return_value=session): client=Client({})
        with patch('oreilly_kindle.transport.validate_url',return_value=['93.184.216.34']),patch('oreilly_kindle.transport.time.sleep'):
            self.assertIn(b'CAPTCHA',client.get_bytes('https://learning.oreilly.com/chapter'))

    def test_connected_address_is_pinned_and_proxy_disabled(self):
        from curl_cffi.const import CurlOpt
        class CaptureSession(Session):
            curl_options={}
            def get(self,url,**kwargs):
                self.options=dict(self.curl_options)
                return super().get(url,**kwargs)
        session=CaptureSession([Response()])
        with patch('oreilly_kindle.transport.create_session',return_value=session): client=Client({})
        with patch('oreilly_kindle.transport.validate_url',return_value=['93.184.216.34']),patch('oreilly_kindle.transport.time.sleep'):
            client.get_bytes('https://learning.oreilly.com/chapter')
        self.assertEqual(session.options.get(CurlOpt.PROXY),b'')
        self.assertEqual(session.options.get(CurlOpt.RESOLVE),[b'learning.oreilly.com:443:93.184.216.34'])

    def test_linked_file_is_reported_even_if_explicit_stage_unlink_would_fail(self):
        from oreilly_kindle.download import download
        original=Path.unlink
        def fail_book_unlink(path,*args,**kwargs):
            if path.name=='book.epub': raise OSError('cannot unlink stage')
            return original(path,*args,**kwargs)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);cookies=root/'session.json';cookies.write_text('{"orm-jwt":"dummy"}')
            with patch('oreilly_kindle.download.Client',OfflineClient),patch.object(Path,'unlink',fail_book_unlink):
                paths=download('0131177052',cookies_path=cookies,output=root/'out',format='epub',overwrite=False,progress=lambda _:None)
            self.assertEqual(len(paths),1)
            self.assertTrue(paths[0].is_file())

    def test_resource_progress_is_visible_without_printing_session_or_urls(self):
        messages=[]
        with tempfile.TemporaryDirectory() as tmp:
            prepare_book(fixture_book(),FixtureClient(),Path(tmp),messages.append)
        self.assertTrue(any(message.startswith('Resource ') for message in messages))
        self.assertFalse(any('https://' in message for message in messages))

    def test_pdf_inline_svg_references_follow_namespaced_ids(self):
        client=FixtureClient()
        client.data[BASE+'one.html']=b'<html><body><h1 id="start">SVG</h1><svg viewBox="0 0 100 100"><defs><linearGradient id="ink"/><g id="square"><rect width="90" height="90"/></g></defs><use xlink:href="#square" fill="url(#ink)" xmlns:xlink="http://www.w3.org/1999/xlink"/></svg></body></html>'
        with tempfile.TemporaryDirectory() as tmp:
            prepared=prepare_book(fixture_book(),client,Path(tmp),lambda _:None)
            result=combined_html(prepared)
            self.assertIn('xlink:href="#chapter-0001--square"',result)
            self.assertIn('#chapter-0001--ink',result)
