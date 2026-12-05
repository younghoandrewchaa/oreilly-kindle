import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from oreilly_kindle.auth import check_session, load_cookies, save_cookies, select_cookies, login
from oreilly_kindle.cli import main, parse_book_id
from oreilly_kindle.errors import Error


class AuthTests(unittest.TestCase):
    def test_book_inputs(self):
        for value in ['0131177052', 'https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html?x=1#anchor']:
            self.assertEqual(parse_book_id(value), '0131177052')
        for value in ['https://evil.example/library/view/book/0131177052/', '../../etc/passwd', 'https://learning.oreilly.com.evil.example/1234567890']:
            with self.assertRaises(Error):
                parse_book_id(value)

    def test_cookie_validation_without_secret_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'session.json'
            for raw in ['{"secret":"sensitive"', '[]', '{}', '{"secret":123}', '{"bad\\nname":"sensitive"}']:
                path.write_text(raw)
                with self.assertRaises(Error) as raised:
                    load_cookies(path)
                self.assertNotIn('sensitive', str(raised.exception))
            path.write_text('{"orm-jwt":"sensitive"}')
            self.assertEqual(load_cookies(path), {'orm-jwt': 'sensitive'})

    def test_expired_session_token_is_rejected_without_secret_leak(self):
        import base64, time
        def jwt(exp):
            payload = base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).rstrip(b'=').decode()
            return 'eyJhbGciOiJIUzI1NiJ9.' + payload + '.sensitive'
        with self.assertRaises(Error) as raised:
            check_session({'orm-jwt': jwt(time.time() - 60)})
        self.assertIn('expired', str(raised.exception))
        self.assertIn('login', str(raised.exception))
        self.assertNotIn('sensitive', str(raised.exception))
        check_session({'orm-jwt': jwt(time.time() + 3600)})
        check_session({'orm-jwt': 'opaque'})
        check_session({'_abck': 'x'})

    def test_cookie_file_private_and_no_clobber(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'session.json'
            save_cookies(path, {'orm-jwt': 'first'})
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with self.assertRaises(Error):
                save_cookies(path, {'orm-jwt': 'second'})
            self.assertEqual(load_cookies(path), {'orm-jwt': 'first'})
            save_cookies(path, {'orm-jwt': 'second'}, overwrite=True)
            self.assertEqual(load_cookies(path), {'orm-jwt': 'second'})

    def test_domain_expiry_and_ambiguous_cookie_filtering(self):
        base = {'name': 'session', 'value': 'one', 'domain': '.oreilly.com', 'path': '/', 'expires': -1}
        cookies = [base, dict(base, domain='eviloreilly.com'), dict(base, name='expired', expires=1)]
        self.assertEqual(select_cookies(cookies), {'session': 'one'})
        with self.assertRaises(Error):
            select_cookies([base, dict(base, domain='learning.oreilly.com', value='two')])

    def test_login_cancel_closes_browser_and_does_not_write(self):
        from unittest.mock import MagicMock
        driver = MagicMock()
        browser = driver.chromium.launch.return_value
        context = browser.new_context.return_value
        with tempfile.TemporaryDirectory() as tmp, patch('oreilly_kindle.auth.browser_driver') as factory:
            factory.return_value.__enter__.return_value = driver
            with patch('builtins.input', side_effect=EOFError), self.assertRaises(Error):
                login(Path(tmp) / 'session.json')
            self.assertFalse(list(Path(tmp).iterdir()))
        self.assertTrue(browser.close.called)
        self.assertTrue(context.close.called)

    def test_bad_cli_input_has_nonzero_exit_and_no_traceback(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = main(['download', 'https://evil.example/book', '--cookies', 'absent.json'])
        self.assertNotEqual(result, 0)
        self.assertNotIn('Traceback', err.getvalue())

    def test_login_exports_only_applicable_session_after_confirmation(self):
        from unittest.mock import MagicMock
        driver = MagicMock()
        context = driver.chromium.launch.return_value.new_context.return_value
        context.cookies.return_value = [
            {'name':'orm-jwt', 'value':'PRIVATE', 'domain':'.oreilly.com', 'expires':-1},
            {'name':'unrelated', 'value':'OTHER', 'domain':'example.com', 'expires':-1}]
        with tempfile.TemporaryDirectory() as tmp, patch('oreilly_kindle.auth.browser_driver') as factory:
            factory.return_value.__enter__.return_value = driver
            path = Path(tmp)/'session.json'
            with patch('builtins.input',return_value='save'):
                login(path)
            self.assertEqual(load_cookies(path), {'orm-jwt':'PRIVATE'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_login_existing_file_refused_before_browser_opens(self):
        with tempfile.TemporaryDirectory() as tmp, patch('oreilly_kindle.auth.browser_driver') as factory:
            path=Path(tmp)/'session.json'; path.write_text('{"orm-jwt":"old"}')
            with self.assertRaises(Error): login(path)
            self.assertEqual(load_cookies(path), {'orm-jwt':'old'})
            self.assertFalse(factory.called)
