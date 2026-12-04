"""Turn remote chapters/resources into a self-contained local book."""
from dataclasses import dataclass
import hashlib
import html
import json
import mimetypes
from pathlib import Path
import posixpath
from typing import Callable
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup
import tinycss2

from .errors import Error
from .models import Book


@dataclass
class LocalChapter:
    filename: str
    title: str


@dataclass
class PreparedBook:
    source: Book
    root: Path
    chapters: list[LocalChapter]
    resources: dict[str, str]  # local name -> MIME type
    toc: list[dict]  # title, href, children
    cover: str | None


def css_transform(text: str, rewrite: Callable[[str], str]) -> str:
    """Visit CSS URL tokens including quoted @import, preserving other tokens."""
    nodes = tinycss2.parse_component_value_list(text)

    def walk(tokens):
        importing = False
        for token in tokens:
            if token.type == 'at-keyword':
                importing = token.value.lower() == 'import'
            elif token.type == 'literal' and token.value == ';':
                importing = False
            elif importing and token.type == 'string':
                token.value = rewrite(token.value)
                token.representation = json.dumps(token.value)
                importing = False
            elif token.type == 'url':
                token.value = rewrite(token.value)
                token.representation = 'url(' + json.dumps(token.value) + ')'
            elif token.type == 'function' and token.lower_name == 'url':
                args = [t for t in token.arguments if t.type not in {'whitespace', 'comment'}]
                if len(args) != 1 or args[0].type != 'string':
                    raise Error('Unsupported CSS resource URL.')
                value = rewrite(args[0].value)
                token.arguments = tinycss2.parse_component_value_list(json.dumps(value))
            elif hasattr(token, 'content'):
                walk(token.content)
            elif hasattr(token, 'arguments'):
                walk(token.arguments)
            elif token.type == 'error':
                raise Error('Cannot parse a stylesheet resource reference.')
    walk(nodes)
    return tinycss2.serialize(nodes)


def media_type(name: str, body: bytes) -> str:
    if body.lstrip().startswith(b'<svg') or b'<svg' in body[:300]:
        return 'image/svg+xml'
    if body.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if body.startswith(b'\x89PNG'):
        return 'image/png'
    return mimetypes.guess_type(name)[0] or 'application/octet-stream'


def xhtml(title: str, body: str, head: str = '', language: str = 'en') -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'lang="{html.escape(language, quote=True)}"><head><title>{html.escape(title)}</title>'
            f'{head}</head><body>{body}</body></html>')


class ResourceStore:
    def __init__(self, client, root: Path):
        self.client, self.root = client, root
        self.names: dict[str, str] = {}
        self.resources: dict[str, str] = {}
        self.active: set[str] = set()

    def fetch(self, url: str, *, css: bool = False) -> str:
        url, fragment = urldefrag(url)
        parts = urlsplit(url)
        if parts.scheme == 'data':
            return url + ('#' + fragment if fragment else '')
        if parts.scheme != 'https':
            raise Error('Book references an unsupported resource protocol.')
        if css and url in self.active:
            return 'data:text/css,'  # Ignore the import edge closing a cycle.
        if url in self.names:
            return self.names[url] + ('#' + fragment if fragment else '')
        if len(self.names) >= 10000:
            raise Error('Book resource limit exceeded.')
        body = self.client.get_bytes(url)
        if not body:
            raise Error('A required resource was empty.')
        suffix = Path(unquote(parts.path)).suffix.lower()
        if css:
            suffix = '.css'
        mime = 'text/css' if css else media_type(parts.path, body)
        if not suffix or len(suffix) > 10 or not suffix[1:].isalnum():
            suffix = mimetypes.guess_extension(mime) or '.bin'
        name = 'assets/' + hashlib.sha256(url.encode()).hexdigest()[:24] + suffix
        # Register before descending so cyclic CSS imports terminate.
        self.names[url] = name
        self.resources[name] = mime
        if css:
            self.active.add(url)
            def rewrite(ref):
                if ref.startswith(('data:', '#')):
                    return ref
                target = self.fetch(urljoin(url, ref), css=urlsplit(ref).path.lower().endswith('.css'))
                return target if target.startswith('data:') else posixpath.relpath(target, 'assets')
            body = css_transform(body.decode('utf-8-sig'), rewrite).encode('utf-8')
            self.active.remove(url)
        elif mime == 'image/svg+xml':
            # An SVG is itself a document; localize its image/style dependencies too.
            soup = BeautifulSoup(body, 'xml')
            for node in soup.find_all(True):
                for attr in list(node.attrs):
                    if attr.lower().startswith('on'):
                        del node[attr]
                if node.name == 'script':
                    node.decompose()
                    continue
                for attr in ('href', 'xlink:href'):
                    if node.get(attr) and not node[attr].startswith('#'):
                        ref = self.fetch(urljoin(url, node[attr]))
                        node[attr] = ref if ref.startswith('data:') else posixpath.relpath(ref, 'assets')
                if node.get('style'):
                    node['style'] = css_transform(node['style'], lambda ref: ref if ref.startswith(('data:', '#')) else posixpath.relpath(self.fetch(urljoin(url, ref)), 'assets'))
            body = soup.encode('utf-8')
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return name + ('#' + fragment if fragment else '')


def prepare_book(book: Book, client, root: Path, progress: Callable[[str], None]) -> PreparedBook:
    root.mkdir(parents=True, exist_ok=True)
    store = ResourceStore(client, root)
    local = [LocalChapter(f'chapter-{i:04d}.xhtml', ch.title) for i, ch in enumerate(book.chapters, 1)]
    by_filename = {ch.filename: entry.filename for ch, entry in zip(book.chapters, local)}
    by_url = {urldefrag(ch.url)[0]: entry.filename for ch, entry in zip(book.chapters, local)}

    def chapter_link(ref: str, chapter=None) -> str | None:
        parts = urlsplit(ref)
        path = unquote(parts.path)
        if chapter:
            absolute = urldefrag(urljoin(chapter.url, ref))[0]
            if absolute in by_url:
                target = by_url[absolute]
                return target + ('#' + parts.fragment if parts.fragment else '')
        if '-/' in path:
            path = path.split('-/', 1)[1]
        elif f'/{book.identifier}/' in path and (not parts.hostname or parts.hostname == 'learning.oreilly.com'):
            path = path.split(f'/{book.identifier}/', 1)[1]
        elif chapter and not parts.scheme and not path.startswith('/'):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(chapter.filename), path))
        if path in by_filename:
            return by_filename[path] + ('#' + parts.fragment if parts.fragment else '')
        return None

    for ch, entry in zip(book.chapters, local):
        progress(f'Chapter {local.index(entry) + 1}/{len(local)}: {ch.title}')
        raw = client.get_bytes(ch.url)
        if not raw:
            raise Error('A required chapter was empty.')
        soup = BeautifulSoup(raw, 'lxml')
        container = soup.find(id='sbo-rt-content') or soup.body
        if not container or not (container.get_text(strip=True) or container.find(['img', 'svg'])):
            raise Error('A chapter had no readable content.')
        all_assets = ch.images + ch.stylesheets

        def resolve_resource(ref):
            if ref.startswith('data:'):
                return ref
            if not urlsplit(ref).scheme and not ref.startswith('/'):
                matching = [u for u in all_assets if unquote(urlsplit(u).path).endswith('/' + unquote(urlsplit(ref).path).lstrip('./'))]
                if len(matching) == 1:
                    return urljoin(ch.url, matching[0])
            return urljoin(ch.url, ref)

        def resource(ref, css=False):
            if ref.startswith('#'):
                return ref
            return store.fetch(resolve_resource(ref), css=css)

        css_urls = list(ch.stylesheets)
        for link in soup.find_all('link', href=True):
            if 'stylesheet' in link.get('rel', []):
                css_urls.append(link['href'])
        head = ''.join(f'<link rel="stylesheet" href="{html.escape(resource(ref, True), quote=True)}"/>' for ref in dict.fromkeys(css_urls))
        # Head styles must travel with extracted body content.
        for style in soup.head.find_all('style') if soup.head else []:
            value = style.get('data-template') or style.get_text()
            head += '<style>' + html.escape(css_transform(value, resource)) + '</style>'
        for node in list(container.find_all(True)):
            if node.decomposed:
                continue
            if node.name in {'script', 'iframe', 'object', 'embed', 'form', 'base', 'link'}:
                node.decompose()
                continue
            for attr in list(node.attrs):
                if attr.lower().startswith('on') or attr in {'srcset', 'integrity', 'crossorigin'}:
                    del node[attr]
            if node.get('style'):
                node['style'] = css_transform(node['style'], resource)
            if node.name == 'style':
                node.string = css_transform(node.get('data-template') or node.get_text(), resource)
                node.attrs.pop('data-template', None)
            for attr in ('src', 'poster', 'xlink:href'):
                if node.get(attr):
                    node[attr] = resource(node[attr])
            if node.get('href'):
                ref = node['href']
                if node.name not in {'a', 'area'}:
                    node['href'] = resource(ref)
                elif ref.startswith('#'):
                    pass
                else:
                    target = chapter_link(ref, ch)
                    if target:
                        node['href'] = target
                    elif urlsplit(ref).scheme in {'https', 'http', 'mailto', 'tel'}:
                        pass
                    elif urlsplit(ref).scheme:
                        del node['href']
                    else:
                        raise Error('A book link points to a missing chapter.')
        for img in ch.images:
            resource(img)
        body = container.decode_contents(formatter='minimal') if container.name == 'body' else container.decode(formatter='minimal')
        (root / entry.filename).write_text(xhtml(entry.title, body, head, book.language), encoding='utf-8')

    def navigation(items):
        result = []
        for item in items:
            ref = item.get('reference_id') or item.get('href') or ''
            target = chapter_link(ref) if ref else None
            children = navigation(item.get('children', []))
            if ref and not target:
                raise Error('Table of contents points to a missing chapter.')
            result.append({'title': item.get('title') or 'Contents', 'href': target, 'children': children})
        return result
    toc = navigation(book.toc) if book.toc else [{'title': c.title, 'href': c.filename, 'children': []} for c in local]
    cover = store.fetch(urljoin('https://learning.oreilly.com/', book.cover_url)) if book.cover_url else None
    return PreparedBook(book, root, local, store.resources, toc, cover)
