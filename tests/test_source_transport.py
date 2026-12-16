import json
import socket
import unittest
from unittest.mock import patch
from oreilly_kindle.errors import Error
from oreilly_kindle.transport import Client, validate_url
from oreilly_kindle.source import fetch_book, package_metadata

BASE = 'https://learning.oreilly.com/api/v2'

class Response:
    def __init__(self, status=200, body=b'ok', headers=None):
        self.status_code, self.content, self.headers = status, body, headers or {}

class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = next(self.responses)
        if isinstance(result, Exception):
            raise result
        return result
    def close(self):
        pass

class TransportTests(unittest.TestCase):
    @patch('oreilly_kindle.transport.time.sleep')
    def test_temporary_dns_failure_is_retried(self, _):
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]
        with patch('oreilly_kindle.transport.socket.getaddrinfo', side_effect=[socket.gaierror(socket.EAI_AGAIN, 'temporary'), public]):
            self.assertEqual(validate_url('https://cdn.example/image.png'), ['93.184.216.34'])

    @patch('oreilly_kindle.transport.time.sleep')
    def test_dns_failure_reports_host_without_credentials_or_query(self, _):
        with patch('oreilly_kindle.transport.socket.getaddrinfo', side_effect=socket.gaierror(socket.EAI_AGAIN, 'SECRET')) as resolve:
            with self.assertRaises(Error) as raised:
                validate_url('https://cdn.example/image.png?token=SECRET')
        self.assertEqual(resolve.call_count, 3)
        message = str(raised.exception)
        self.assertIn('cdn.example', message)
        self.assertIn('DNS', message)
        self.assertNotIn('SECRET', message)

    def test_private_dns_answer_is_rejected_without_retry(self):
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        with patch('oreilly_kindle.transport.socket.getaddrinfo', return_value=private) as resolve:
            with self.assertRaises(Error) as raised:
                validate_url('https://cdn.example/image.png')
        self.assertEqual(resolve.call_count, 1)
        self.assertIn('non-public', str(raised.exception))

    def test_unknown_host_reports_dns_failure_without_retry(self):
        with patch('oreilly_kindle.transport.socket.getaddrinfo', side_effect=socket.gaierror(socket.EAI_NONAME, 'unknown host')) as resolve:
            with self.assertRaises(Error) as raised:
                validate_url('https://missing.example/asset.png')
        self.assertEqual(resolve.call_count, 1)
        self.assertIn('missing.example', str(raised.exception))
        self.assertIn('DNS', str(raised.exception))

    def client(self, responses):
        session = Session(responses)
        with patch('oreilly_kindle.transport.create_session', return_value=session):
            client = Client({'orm-jwt': 'SECRET'})
        return client, session

    @patch('oreilly_kindle.transport.time.sleep')
    def test_cross_host_redirect_strips_cookies(self, _):
        client, session = self.client([Response(302, headers={'Location': 'https://cdn.example/image.png'}), Response()])
        with patch('oreilly_kindle.transport.validate_url', return_value=['93.184.216.34']):
            self.assertEqual(client.get_bytes('https://learning.oreilly.com/image'), b'ok')
        self.assertEqual(session.calls[0][1]['headers']['Cookie'], 'orm-jwt=SECRET')
        self.assertNotIn('Cookie', session.calls[1][1]['headers'])
        self.assertFalse(session.calls[0][1]['allow_redirects'])

    @patch('oreilly_kindle.transport.time.sleep')
    def test_retry_is_bounded_and_auth_errors_hide_tokens(self, _):
        client, session = self.client([Response(503), Response(429), Response()])
        with patch('oreilly_kindle.transport.validate_url', return_value=['93.184.216.34']):
            self.assertEqual(client.get_bytes('https://learning.oreilly.com/test'), b'ok')
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(session.calls[0][1]['timeout'], 30)
        for status in [401, 403, 500]:
            client, session = self.client([Response(status)] * 3)
            with patch('oreilly_kindle.transport.validate_url', return_value=['93.184.216.34']), self.assertRaises(Error) as result:
                client.get_bytes('https://learning.oreilly.com/test?token=SECRET')
            self.assertNotIn('SECRET', str(result.exception))
        self.assertEqual(len(session.calls), 3)

    def test_unsafe_urls_rejected_before_requests(self):
        client, session = self.client([])
        for url in ['http://learning.oreilly.com/foo', 'https://127.0.0.1/foo', 'https://user:SECRET@learning.oreilly.com/', 'file:///etc/passwd']:
            with self.assertRaises(Error):
                client.get_bytes(url)
        self.assertEqual(session.calls, [])

class SourceTests(unittest.TestCase):
    def test_epub3_package_cover_and_paginated_file_listing(self):
        files = BASE + '/epubs/urn:orm:book:0131177052/files/'
        data = {
            files + '?limit=1000': {'results': [], 'next': '?offset=1000'},
            files + '?offset=1000': {'results': [{'url': files + 'OPS/book.opf', 'media_type': 'application/oebps-package+xml'}]}}
        class Fake:
            def get_json(self, url): return data[url]
            def get_bytes(self, url):
                return b'''<package xmlns="http://www.idpf.org/2007/opf"><metadata/>
                  <manifest><item href="../images/cover.png" media-type="image/png" properties="cover-image"/></manifest></package>'''
        self.assertEqual(package_metadata(Fake(), files), ([], files + 'images/cover.png'))

    def test_unavailable_package_does_not_break_download_metadata(self):
        data = self.fixture()
        files = BASE + '/epubs/urn:orm:book:0131177052/files/'
        data[BASE + '/epubs/urn:orm:book:0131177052/']['files'] = files
        class Fake:
            def get_json(self, url):
                if url.startswith(files): raise Error('Package unavailable')
                return data[url]
        book = fetch_book(Fake(), '0131177052')
        self.assertEqual(book.authors, ['Michael Feathers'])
        self.assertIsNone(book.cover_url)

    def test_original_package_supplies_missing_korean_author_and_cover(self):
        data = self.fixture()
        package_url = BASE + '/epubs/urn:orm:book:0131177052/files/content.opf'
        files_url = BASE + '/epubs/urn:orm:book:0131177052/files/'
        data[BASE + '/epubs/urn:orm:book:0131177052/']['files'] = files_url
        data[BASE + '/search/?query=0131177052&limit=1'] = {'results': []}
        data[files_url + '?limit=1000'] = {'results': [
            {'url': package_url, 'media_type': 'application/oebps-package+xml'}]}
        package = '''<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <metadata><dc:creator>토머스 닐드</dc:creator><meta name="cover" content="cover-id"/></metadata>
          <manifest><item id="cover-id" href="bg1.png" media-type="image/png"/></manifest>
        </package>'''.encode()
        class Fake:
            def get_json(self, url): return data[url]
            def get_bytes(self, url):
                if url != package_url: raise AssertionError(url)
                return package
        book = fetch_book(Fake(), '0131177052')
        self.assertEqual(book.authors, ['토머스 닐드'])
        self.assertEqual(book.cover_url, files_url + 'bg1.png')

    def fixture(self):
        def chapter(name):
            return {'reference_id': 'urn:orm:book:0131177052/-/' + name, 'title': name, 'content_url': 'https://learning.oreilly.com/' + name, 'related_assets': {}}
        return {
            BASE + '/epubs/urn:orm:book:0131177052/': {'title':'Working Effectively', 'language':'en', 'spine': BASE + '/spine'},
            BASE + '/search/?query=0131177052&limit=1': {'results':[{'authors':['Michael Feathers']}]},
            BASE + '/epub-chapters/?epub_identifier=urn:orm:book:0131177052': {'results':[chapter('ch2.html')], 'next': BASE + '/page2'},
            BASE + '/page2': {'results':[chapter('ch1.html')]},
            BASE + '/epubs/urn:orm:book:0131177052/table-of-contents/': [{'title':'Chapter 1', 'reference_id':'urn:orm:book:0131177052/-/ch1.html'}],
            BASE + '/spine': ['ch1.html', 'ch2.html']
        }

    def test_pagination_and_spine_order(self):
        data = self.fixture()
        class Fake:
            def get_json(self, url): return data[url]
        book = fetch_book(Fake(), '0131177052')
        self.assertEqual([c.filename for c in book.chapters], ['ch1.html', 'ch2.html'])
        self.assertEqual(book.authors, ['Michael Feathers'])

    def test_toc_fallback_and_cycle_rejection(self):
        data = self.fixture()
        data[BASE + '/epubs/urn:orm:book:0131177052/'].pop('spine')
        class Fake:
            def get_json(self, url): return data[url]
        self.assertEqual(fetch_book(Fake(), '0131177052').chapters[0].filename, 'ch1.html')
        data[BASE + '/page2']['next'] = BASE + '/page2'
        with self.assertRaises(Error): fetch_book(Fake(), '0131177052')

    def test_missing_chapters_and_unsafe_filenames_fail(self):
        for chapters in [[], [{'reference_id':'urn:orm:book:0131177052/-/../../secret', 'content_url':'https://learning.oreilly.com/ch1'}]]:
            data = self.fixture()
            data[BASE + '/epub-chapters/?epub_identifier=urn:orm:book:0131177052'] = {'results': chapters}
            class Fake:
                def get_json(self, url): return data[url]
            with self.assertRaises(Error): fetch_book(Fake(), '0131177052')
