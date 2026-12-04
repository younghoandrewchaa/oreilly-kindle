"""Terminal entry point."""
import argparse
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from .auth import login
from .errors import Error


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Export a book from your O’Reilly session for personal offline reading.')
    sub = parser.add_subparsers(dest='command', required=True)
    get = sub.add_parser('download', help='Export a complete book')
    get.add_argument('book')
    get.add_argument('--format', choices=['epub', 'pdf', 'both'], default='epub')
    get.add_argument('--output', type=Path, default=Path('books'))
    for child in [get, sub.add_parser('login', help='Open a fresh browser to sign in and save cookies')]:
        child.add_argument('--cookies', type=Path, required=True)
        child.add_argument('--overwrite', action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.command == 'login':
            login(args.cookies, overwrite=args.overwrite)
            print(f'Cookies saved: {args.cookies.expanduser().absolute()}')
        else:
            identifier = parse_book_id(args.book)
            from .download import download
            paths = download(identifier, cookies_path=args.cookies, output=args.output,
                             format=args.format, overwrite=args.overwrite,
                             progress=lambda message: print(message, file=sys.stderr))
            for path in paths:
                print(path)
        return 0
    except KeyboardInterrupt:
        print('Cancelled.', file=sys.stderr)
        return 130
    except (Error, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
