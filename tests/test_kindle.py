import unittest
from pathlib import Path
from unittest.mock import patch

from oreilly_kindle.cli import main


@patch('oreilly_kindle.cli.sys.platform', 'darwin')
@patch('oreilly_kindle.cli.subprocess.run')
@patch('oreilly_kindle.download.download')
class KindleTests(unittest.TestCase):
    args = ['download', '0131177052', '--jwt', 'test-token']

    def test_local_by_default(self, download, run):
        download.return_value = [Path('book.epub')]
        self.assertEqual(main(self.args), 0)
        run.assert_not_called()

    def test_sends_only_published_paths(self, download, run):
        paths = [Path('My Book.epub'), Path('My Book.pdf')]
        download.return_value = paths
        run.return_value.returncode = 0
        run.return_value.stdout = 'clicked\n'
        self.assertEqual(main(self.args + ['--format', 'both', '--send-to-kindle']), 0)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[4:], [p.absolute() for p in paths])
        self.assertNotIn('test-token', command)

    def test_no_retry_on_failure(self, download, run):
        download.return_value = [Path('book.pdf')]
        run.return_value.returncode = 1
        self.assertEqual(main(self.args + ['--send-to-kindle']), 1)
        run.assert_called_once()
