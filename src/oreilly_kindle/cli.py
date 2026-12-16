"""Terminal entry point."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

from .errors import Error
from .auth import load_session, save_session


def parse_book_id(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r'[0-9]{9}[0-9Xx]|[0-9]{13}', value):
        return value
    parsed = urlsplit(value)
    if parsed.scheme == 'https' and parsed.hostname == 'learning.oreilly.com' and not parsed.username and not parsed.password:
        match = re.fullmatch(r'/library/view/[^/]+/([0-9]{9}[0-9Xx]|[0-9]{13})(?:/.*)?', parsed.path)
        if match:
            return match[1]
    raise Error('Supply an O’Reilly book/chapter HTTPS URL or a 10/13-character book identifier.')


def read_hidden_line(fd: int) -> str:
    """Read a line without echo or the terminal's line mode, which caps a line at 1024 bytes on macOS."""
    import termios
    saved = termios.tcgetattr(fd)
    raw = termios.tcgetattr(fd)
    raw[3] &= ~(termios.ECHO | termios.ICANON)  # Keep ISIG so Ctrl-C still interrupts.
    raw[6][termios.VMIN], raw[6][termios.VTIME] = 1, 0
    termios.tcsetattr(fd, termios.TCSAFLUSH, raw)
    chars = bytearray()
    try:
        while True:
            byte = os.read(fd, 1)
            if byte in (b'', b'\x04') and not chars:
                raise EOFError
            if byte in (b'\n', b'\r', b'', b'\x04'):
                return chars.decode('utf-8', errors='replace')
            if byte in (b'\x7f', b'\x08'):
                del chars[-1:]
            else:
                chars += byte
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, saved)
        print(file=sys.stderr)


def ask(prompt: str, *, secret: bool = False) -> str:
    """Prompt on the terminal; stdout stays reserved for the exported file paths."""
    if not sys.stdin.isatty():
        raise Error('Supply the book URL and --jwt, or run in a terminal to be asked for them.')
    try:
        print(prompt, end='', file=sys.stderr, flush=True)
        return read_hidden_line(sys.stdin.fileno()) if secret else input()
    except EOFError:
        raise Error('Cancelled; nothing downloaded.') from None


def send_to_kindle(paths: list[Path]) -> None:
    print('Opening Send to Kindle in Chrome. Sign in if needed and leave the tab open.', file=sys.stderr)
    try:
        result = subprocess.run(
            ['/usr/bin/osascript', '-l', 'JavaScript', Path(__file__).with_name('kindle.js'),
             *(path.absolute() for path in paths)],
            capture_output=True, text=True, timeout=240,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if not result or result.returncode or result.stdout.strip() != 'clicked':
        raise Error('Export saved. Could not confirm the Send click. Check Amazon before retrying. '
                    'Allow macOS Automation for Chrome and enable View > Developer > '
                    'Allow JavaScript from Apple Events in Chrome.')
    print('Clicked Send. Check the Amazon tab for upload and conversion status.', file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Export a book from your O’Reilly session for personal offline reading.')
    sub = parser.add_subparsers(dest='command', required=True)
    get = sub.add_parser('download', help='Export a complete book')
    get.add_argument('book', nargs='?', help='Book or chapter URL, or book identifier (asked if omitted)')
    get.add_argument('--format', choices=['epub', 'pdf', 'both'])
    get.add_argument('--output', type=Path, default=Path('books'))
    get.add_argument('--jwt', help='Value of your orm-jwt cookie from learning.oreilly.com (asked if omitted)')
    get.add_argument('--overwrite', action='store_true')
    get.add_argument('--send-to-kindle', action='store_true',
                      help='Submit all exported files through Amazon UK in Google Chrome (macOS)')
    args = parser.parse_args(argv)
    try:
        if args.send_to_kindle and sys.platform != 'darwin':
            raise Error('--send-to-kindle requires Google Chrome on macOS.')
        identifier = parse_book_id(args.book if args.book is not None else ask('Book or chapter URL: '))
        jwt = args.jwt if args.jwt is not None else load_session()
        if jwt is None:
            jwt = ask('orm-jwt cookie value (input hidden): ', secret=True)
        def remember_session():
            try:
                save_session(jwt)
            except OSError:
                print('Warning: could not save the session for future downloads.', file=sys.stderr)
        def choose_pdf_derived_format():
            answer = ask('This book is PDF-derived. Download it as PDF instead? [y/N]: ')
            return 'pdf' if answer.strip().lower() in {'y', 'yes'} else 'epub'
        from .download import download
        paths = download(identifier, jwt=jwt, output=args.output,
                         format=args.format or 'epub', overwrite=args.overwrite,
                         progress=lambda message: print(message, file=sys.stderr),
                         on_authenticated=remember_session,
                         choose_pdf_derived_format=choose_pdf_derived_format if args.format is None and sys.stdin.isatty() else None)
        for path in paths:
            print(path, flush=True)
        if args.send_to_kindle:
            send_to_kindle(paths)
        return 0
    except KeyboardInterrupt:
        print('Cancelled.', file=sys.stderr)
        return 130
    except (Error, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
