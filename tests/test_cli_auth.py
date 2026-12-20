import contextlib
import io
import json
import base64
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from oreilly_kindle.auth import check_session, session_cookies
from oreilly_kindle.cli import main, parse_book_id
from oreilly_kindle.errors import Error


class AuthTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {'XDG_CONFIG_HOME': directory.name})
        environment.start()
        self.addCleanup(environment.stop)

    @patch('sys.stdin.isatty', return_value=False)
    def test_saved_token_skips_prompt_until_expiry(self, _isatty):
        from oreilly_kindle.auth import save_session, load_session
        payload = base64.urlsafe_b64encode(json.dumps({'exp': time.time() + 3600}).encode()).rstrip(b'=').decode()
        token = 'header.' + payload + '.SECRET'
        save_session(token)
        self.assertEqual(load_session(), token)
        path = Path(os.environ['XDG_CONFIG_HOME']) / 'oreilly-kindle/session.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch('oreilly_kindle.cli.ask', side_effect=AssertionError('unexpected token prompt')), \
             patch('oreilly_kindle.download.download', return_value=[]) as download:
            self.assertEqual(main(['download', '0131177052']), 0)
        self.assertEqual(download.call_args.kwargs['jwt'], token)
        self.assertEqual(download.call_args.kwargs['format'], 'epub')
        with patch('oreilly_kindle.cli.ask', side_effect=AssertionError('unexpected token prompt')), \
             patch('oreilly_kindle.download.download', return_value=[]) as download:
            self.assertEqual(main(['download', '0131177052', '--jwt', 'OVERRIDE']), 0)
        self.assertEqual(download.call_args.kwargs['jwt'], 'OVERRIDE')
        with patch('oreilly_kindle.auth.time.time', return_value=time.time() + 7200):
            self.assertIsNone(load_session())
            with patch('oreilly_kindle.cli.ask', return_value='FRESH') as ask, \
                 patch('oreilly_kindle.download.download', return_value=[]):
                self.assertEqual(main(['download', '0131177052']), 0)
            self.assertEqual(ask.call_count, 1)

    def test_malformed_saved_session_is_ignored(self):
        from oreilly_kindle.auth import load_session
        path = Path(os.environ['XDG_CONFIG_HOME']) / 'oreilly-kindle/session.json'
        path.parent.mkdir(parents=True)
        for raw in ['invalid json', '{}', '[]', '{"jwt": "opaque"}']:
            path.write_text(raw)
            self.assertIsNone(load_session())

    def test_book_inputs(self):
        for value in ['0131177052', 'https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html?x=1#anchor']:
            self.assertEqual(parse_book_id(value), '0131177052')
        for value in ['https://evil.example/library/view/book/0131177052/', '../../etc/passwd', 'https://learning.oreilly.com.evil.example/1234567890']:
            with self.assertRaises(Error):
                parse_book_id(value)

    def test_jwt_becomes_single_cookie_and_bad_values_do_not_leak(self):
        self.assertEqual(session_cookies(' abc.def.ghi \n'), {'orm-jwt': 'abc.def.ghi'})
        for raw in ['', '   ', 'sensitive;x=1', 'sensitive\nvalue', 'sensitive value']:
            with self.assertRaises(Error) as raised:
                session_cookies(raw)
            self.assertNotIn('sensitive', str(raised.exception))

    def test_expired_session_token_is_rejected_without_secret_leak(self):
        import base64, time
        def jwt(exp):
            payload = base64.urlsafe_b64encode(json.dumps({'exp': exp}).encode()).rstrip(b'=').decode()
            return 'eyJhbGciOiJIUzI1NiJ9.' + payload + '.sensitive'
        with self.assertRaises(Error) as raised:
            check_session({'orm-jwt': jwt(time.time() - 60)})
        self.assertIn('expired', str(raised.exception))
        self.assertIn('fresh orm-jwt', str(raised.exception))
        self.assertNotIn('sensitive', str(raised.exception))
        check_session({'orm-jwt': jwt(time.time() + 3600)})
        check_session({'orm-jwt': 'opaque'})
        check_session({'_abck': 'x'})

    def test_bad_cli_input_has_nonzero_exit_and_no_traceback(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = main(['download', 'https://evil.example/book', '--jwt', 'x'])
        self.assertNotEqual(result, 0)
        self.assertNotIn('Traceback', err.getvalue())

    @patch('sys.stdin.isatty', return_value=True)
    def test_format_prompt_follows_book_and_token(self, _isatty):
        with patch('oreilly_kindle.cli.ask', side_effect=['0131177052', 'TOKEN', '']) as ask, \
             patch('oreilly_kindle.download.download', return_value=[]) as download:
            self.assertEqual(main([]), 0)
        self.assertEqual([c.kwargs.get('secret', False) for c in ask.call_args_list],
                         [False, True, False])
        self.assertEqual(download.call_args.args, ('0131177052',))
        self.assertEqual(download.call_args.kwargs['jwt'], 'TOKEN')
        self.assertEqual(download.call_args.kwargs['format'], 'epub')

    @patch('sys.stdin.isatty', return_value=True)
    def test_format_retries_and_explicit_format_skips_prompt(self, _isatty):
        args = ['download', '0131177052', '--jwt', 'TOKEN']
        with patch('oreilly_kindle.cli.ask', side_effect=['invalid', ' PDF ']), \
             patch('oreilly_kindle.download.download', return_value=[]) as download, \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(args), 0)
            self.assertEqual(download.call_args.kwargs['format'], 'pdf')
            self.assertEqual(main(args + ['--format', 'both']), 0)
            self.assertEqual(download.call_args.kwargs['format'], 'both')

    def test_bad_link_is_rejected_before_token_is_asked(self):
        from unittest.mock import patch
        with patch('oreilly_kindle.cli.ask', return_value='https://evil.example/') as ask, \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(['download']), 1)
        self.assertEqual(ask.call_count, 1)

    def test_without_terminal_missing_inputs_fail_cleanly(self):
        from unittest.mock import patch
        err = io.StringIO()
        with patch('sys.stdin', io.StringIO('')), contextlib.redirect_stderr(err):
            self.assertEqual(main(['download', '0131177052']), 1)
        self.assertIn('--jwt', err.getvalue())
