"""Read the observed O'Reilly reader endpoints; not a public API contract."""
from pathlib import PurePosixPath
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urljoin, urlsplit

from .errors import Error
from .models import Book, Chapter

BASE = 'https://learning.oreilly.com/api/v2'


def source_filename(reference: str) -> str:
    name = unquote(reference.split('-/', 1)[-1].split('#', 1)[0])
    if not name or '\\' in name or '\x00' in name or name.startswith('/') or any(part in {'..', ''} for part in name.split('/')) or ':' in name:
        raise Error('Book contains an unsafe chapter filename.')
    return str(PurePosixPath(name))


def toc_filenames(items: list[dict]) -> list[str]:
    result = []
    for item in items:
        ref = item.get('reference_id') or item.get('href')
        if ref:
            name = source_filename(ref)
            if name not in result:
                result.append(name)
        result.extend(name for name in toc_filenames(item.get('children', [])) if name not in result)
    return result


def rows(data) -> list:
    if isinstance(data, list):
        return data
    return data.get('results', data.get('items', []))


def package_metadata(client, files_url: str) -> tuple[list[str], str | None]:
    """Read creators and the declared cover from the publisher's original OPF."""
    separator = '&' if '?' in files_url else '?'
    url = files_url + separator + 'limit=1000'
    seen = set()
    while url:
        if url in seen or urlsplit(url).hostname != 'learning.oreilly.com':
            raise Error('Unexpected package file listing URL.')
        seen.add(url)
        data = client.get_json(url)
        for item in rows(data):
            if item.get('media_type') != 'application/oebps-package+xml':
                continue
            package_url = urljoin(url, item['url'])
            if urlsplit(package_url).hostname != 'learning.oreilly.com':
                raise Error('Unexpected package metadata host.')
            package = ET.fromstring(client.get_bytes(package_url))
            authors = [node.text.strip() for node in package.findall(
                '{*}metadata/{http://purl.org/dc/elements/1.1/}creator') if node.text and node.text.strip()]
            cover_ids = {node.get('content') for node in package.findall('{*}metadata/{*}meta')
                         if node.get('name') == 'cover' and node.get('content')}
            for asset in package.findall('{*}manifest/{*}item'):
                if (asset.get('id') in cover_ids or 'cover-image' in asset.get('properties', '').split()) \
                        and asset.get('media-type', '').startswith('image/') and asset.get('href'):
                    return authors, urljoin(package_url, asset.get('href'))
            return authors, None
        next_url = data.get('next') if isinstance(data, dict) else None
        url = urljoin(url, next_url) if next_url else None
    return [], None


def fetch_book(client, identifier: str) -> Book:
    meta = client.get_json(f'{BASE}/epubs/urn:orm:book:{identifier}/')
    if not isinstance(meta, dict) or not meta.get('title'):
        raise Error('Book metadata is missing its title.')
    # Search is supplemental; expired search tokens must not mask the real metadata request.
    try:
        search_rows = rows(client.get_json(f'{BASE}/search/?query={identifier}&limit=1'))
        search = search_rows[0] if search_rows else {}
    except Error:
        search = {}
    chapters = []
    seen_pages, seen_names = set(), set()
    url = f'{BASE}/epub-chapters/?epub_identifier=urn:orm:book:{identifier}'
    while url:
        if url in seen_pages:
            raise Error('Chapter pagination contains a cycle.')
        if urlsplit(url).hostname != 'learning.oreilly.com':
            raise Error('Unexpected metadata host.')
        seen_pages.add(url)
        data = client.get_json(url)
        for row in rows(data):
            filename = source_filename(row.get('reference_id', ''))
            if filename in seen_names:
                raise Error('Book contains duplicate chapter filenames.')
            seen_names.add(filename)
            content_url = row.get('content_url')
            if not content_url:
                raise Error('A chapter is missing its content URL.')
            assets = row.get('related_assets') or {}
            chapters.append(Chapter(filename, row.get('title') or filename, content_url, assets.get('stylesheets', []), assets.get('images', [])))
        next_url = data.get('next') if isinstance(data, dict) else None
        url = urljoin(url, next_url) if next_url else None
    if not chapters:
        raise Error('No chapters available for this book.')
    toc = rows(client.get_json(f'{BASE}/epubs/urn:orm:book:{identifier}/table-of-contents/'))
    order = []
    if meta.get('spine'):
        spine = rows(client.get_json(meta['spine']))
        for item in spine:
            ref = item if isinstance(item, str) else item.get('reference_id', item.get('href', ''))
            if ref:
                order.append(source_filename(ref))
    if not order:
        order = toc_filenames(toc)
    by_name = {chapter.filename: chapter for chapter in chapters}
    ordered = []
    for name in order:
        if name in by_name:
            ordered.append(by_name.pop(name))
    if ordered:
        # Preserve front matter that precedes the first ordered chapter.
        first = min(chapters.index(ch) for ch in ordered)
        front = [ch for ch in chapters[:first] if ch.filename in by_name and any(key in ch.filename.lower() for key in ('cover', 'title', 'preface', 'pre0', 'toc', 'copyright'))]
        for ch in front:
            by_name.pop(ch.filename)
        chapters = front + ordered + list(by_name.values())
    authors = search.get('authors') or meta.get('authors') or []
    authors = [a if isinstance(a, str) else a.get('name', '') for a in authors]
    authors = [name.strip() for name in authors if name and name.strip()]
    cover = search.get('cover_url') or meta.get('cover_url')
    if (not authors or not cover) and meta.get('files'):
        try:
            package_authors, package_cover = package_metadata(client, meta['files'])
            authors = authors or package_authors
            cover = cover or package_cover
        except (Error, ET.ParseError, KeyError, TypeError, ValueError):
            pass  # Supplemental metadata must not prevent exporting readable chapters.
    return Book(identifier, meta['title'], authors, meta.get('language') or 'en', cover, chapters, toc)
