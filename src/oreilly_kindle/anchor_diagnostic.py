"""Inspect a failing book anchor without exporting content or credentials."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from .auth import load_cookies
from .content import parse_chapter_html
from .errors import Error
from .source import fetch_book
from .transport import Client


def inspect_anchor(raw: bytes, anchor: str) -> dict:
    soup = parse_chapter_html(raw)
    container = soup.find(id='sbo-rt-content') or soup.body

    def targets(root):
        if root is None:
            return []
        values = []
        for node in [root] + list(root.find_all(True)):
            for attribute in ('id', 'xml:id', 'name'):
                if attribute == 'name' and node.name != 'a':
                    continue
                if node.get(attribute):
                    values.append(node[attribute])
        return values

    source = targets(soup)
    exported = targets(container)
    prefix = re.match(r'[a-zA-Z]+\d+', anchor)
    prefix = prefix.group() if prefix else anchor[:4]
    return {
        'source_target_found': anchor in source,
        'export_target_found': anchor in exported,
        'nearby_targets': [value for value in source if value.startswith(prefix)][:40],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cookies', type=Path, required=True)
    parser.add_argument('--book', default='0131177052')
    parser.add_argument('--source-chapter', type=int, default=22)
    parser.add_argument('--target-chapter', type=int, default=24)
    parser.add_argument('--anchor', default='ch13sec1lev1')
    args = parser.parse_args()
    try:
        with Client(load_cookies(args.cookies.expanduser())) as client:
            book = fetch_book(client, args.book)
            if not all(1 <= number <= len(book.chapters) for number in (args.source_chapter, args.target_chapter)):
                raise Error('Chapter number is outside this book.')
            source = book.chapters[args.source_chapter - 1]
            target = book.chapters[args.target_chapter - 1]
            soup = parse_chapter_html(client.get_bytes(source.url))
            links = []
            for node in soup.find_all('a', href=True):
                parts = urlsplit(node['href'])
                if unquote(parts.fragment) == args.anchor:
                    links.append({'path': parts.path, 'fragment': parts.fragment})
            result = {
                'source_chapter': source.filename,
                'target_chapter': target.filename,
                'anchor': args.anchor,
                'source_links': links,
                **inspect_anchor(client.get_bytes(target.url), args.anchor),
            }
            print(json.dumps(result, indent=2))
        return 0
    except Error as error:
        print('Diagnostic stopped: ' + str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
