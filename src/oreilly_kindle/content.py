"""Turn remote chapters/resources into a self-contained local book."""
from dataclasses import dataclass
import hashlib
import html
import json
import mimetypes
from pathlib import Path
import posixpath
import textwrap
import xml.etree.ElementTree as ET
from typing import Callable
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup
import tinycss2
import tinyhtml5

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
    opens_with_cover: bool = False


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



def validate_image(body: bytes, mime: str) -> None:
    signatures = {
        'image/png': lambda: body.startswith(b'\x89PNG\r\n\x1a\n'),
        'image/jpeg': lambda: body.startswith(b'\xff\xd8\xff'),
        'image/gif': lambda: body.startswith((b'GIF87a', b'GIF89a')),
        'image/webp': lambda: body.startswith(b'RIFF') and body[8:12] == b'WEBP',
        'image/bmp': lambda: body.startswith(b'BM'),
        'image/tiff': lambda: body.startswith((b'II*\x00', b'MM\x00*')),
        'image/avif': lambda: body[4:8] == b'ftyp' and b'avif' in body[8:32],
    }
    if mime == 'image/svg+xml':
        try:
            tree = ET.fromstring(body)
            valid = tree.tag.rsplit('}', 1)[-1] == 'svg'
        except ET.ParseError:
            valid = False
    else:
        valid = mime in signatures and signatures[mime]()
    if not valid:
        raise Error('A required image has an invalid or unsupported file signature.')


def xhtml(title: str, body: str, head: str = '', language: str = 'en') -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'lang="{html.escape(language, quote=True)}"><head><title>{html.escape(title)}</title>'
            f'{head}</head><body>{body}</body></html>')



def responsive_image(srcset: str) -> str | None:
    """Pick the largest declared candidate, retaining commas within data URLs."""
    candidates = []
    position = 0
    while position < len(srcset):
        while position < len(srcset) and (srcset[position].isspace() or srcset[position] == ','):
            position += 1
        start = position
        while position < len(srcset) and not srcset[position].isspace():
            position += 1
        raw = srcset[start:position]
        url = raw.rstrip(',')
        descriptor = ''
        if not raw.endswith(','):
            start = position
            while position < len(srcset) and srcset[position] != ',':
                position += 1
            descriptor = srcset[start:position].strip()
        try:
            score = float(descriptor[:-1]) if descriptor.endswith(('w', 'x')) else 1.0
        except ValueError:
            continue
        if url and score > 0:
            candidates.append((score, url))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


class ResourceStore:
    def __init__(self, client, root: Path, progress: Callable[[str], None]):
        self.client, self.root, self.progress = client, root, progress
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
        self.progress(f'Resource {len(self.names) + 1}…')
        body = self.client.get_bytes(url)
        if not body and not css:
            raise Error('A required resource was empty.')
        suffix = Path(unquote(parts.path)).suffix.lower()
        if css:
            suffix = '.css'
        mime = 'text/css' if css else media_type(parts.path, body)
        prefix = body.lstrip()[:512].lower()
        if prefix.startswith((b'<!doctype html', b'<html', b'<head', b'<body')):
            raise Error('A required resource returned an HTML page instead of its content.')
        if mime.startswith('image/'):
            validate_image(body, mime)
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



def parse_chapter_xml(markup: bytes | str) -> BeautifulSoup:
    # Syntax highlighting leaves indentation in whitespace-only nodes between tokens.
    return BeautifulSoup(markup, 'xml', preserve_whitespace_tags={'pre'})


def parse_chapter_html(raw: bytes) -> BeautifulSoup:
    """HTML5 parsing preserves foreign-content names such as SVG viewBox."""
    tree = tinyhtml5.parse(raw, namespace_html_elements=False, default_encoding='utf-8')
    svg_ns = 'http://www.w3.org/2000/svg'
    html_ns = 'http://www.w3.org/1999/xhtml'
    def normalize(node, inherited=html_ns):
        if not isinstance(node.tag, str):
            return
        if node.tag.startswith('{'):
            namespace, name = node.tag[1:].split('}', 1)
        else:
            namespace, name = html_ns, node.tag
        node.tag = name
        if namespace != inherited:
            node.set('xmlns', namespace)
        for key in list(node.attrib):
            if key.startswith('{http://www.w3.org/1999/xlink}'):
                node.set('xlink:' + key.split('}', 1)[1], node.attrib.pop(key))
            elif key.startswith('{http://www.w3.org/2000/xmlns/}'):
                local = key.split('}', 1)[1]
                node.set('xmlns' if local == 'xmlns' else 'xmlns:' + local, node.attrib.pop(key))
            elif key.startswith('{http://www.w3.org/XML/1998/namespace}'):
                node.set('xml:' + key.split('}', 1)[1], node.attrib.pop(key))
        for child in node:
            normalize(child, namespace)
    normalize(tree)
    tree.set('xmlns:epub', 'http://www.idpf.org/2007/ops')
    tree.set('xmlns:xlink', 'http://www.w3.org/1999/xlink')
    return parse_chapter_xml(ET.tostring(tree, encoding='utf-8'))


def positioned_cover(soup):
    """A full-page illustration with separately positioned title lettering."""
    page = soup.select_one('#sbo-rt-content #pdf-main .pdf-page')
    if page and page.select_one('.pf .bi.x0.y0'):
        return page
    return None


def title_cover(book: Book, root: Path) -> str:
    lines = textwrap.wrap(book.title, width=15, max_lines=10, placeholder='…')
    lettering = ''.join(f'<text x="65" y="{230 + i*78}">{html.escape(line)}</text>'
                        for i, line in enumerate(lines))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1400" viewBox="0 0 1000 1400">'
           '<rect width="1000" height="1400" fill="#142d43"/>'
           '<path d="M0 1050 L1000 1300 V1400 H0Z" fill="#278885"/>'
           '<circle cx="830" cy="1180" r="110" fill="#ffc466"/>'
           '<path d="M65 100H260" stroke="#ffc466" stroke-width="14"/>'
           '<g font-family="sans-serif" font-size="58" font-weight="bold" fill="white">'
           + lettering + '</g></svg>')
    (root/'assets').mkdir(exist_ok=True)
    (root/'assets/cover.svg').write_text(svg, encoding='utf-8')
    return 'assets/cover.svg'


def cover_page_image(root: Path, filename: str) -> str | None:
    """The raster image of a chapter that is a picture with little or no text, such as a cover page."""
    soup = parse_chapter_xml((root / filename).read_text(encoding='utf-8'))
    images = soup.body.find_all('img') if soup.body else []
    if len(images) != 1 or len(soup.body.get_text(strip=True)) > 100:
        return None
    name = posixpath.normpath(posixpath.join(posixpath.dirname(filename), unquote(urldefrag(images[0].get('src', ''))[0])))
    if not name.startswith('assets/') or not (root / name).is_file() or not mimetypes.guess_type(name)[0] in {'image/jpeg', 'image/png', 'image/gif'}:
        return None
    return name


def is_blank_chunk(container) -> bool:
    """Recognize served blank pages containing only empty structural markup."""
    if container is None or container.get('id') != 'sbo-rt-content' or container.get_text(strip=True):
        return False
    markers = container.find_all(True)
    return bool(markers) and all(
        node.name in {'br', 'div', 'p'} and not node.get('style', '').strip()
        for node in [container] + markers
    )


def prepare_book(book: Book, client, root: Path, progress: Callable[[str], None]) -> PreparedBook:
    root.mkdir(parents=True, exist_ok=True)
    store = ResourceStore(client, root, progress)
    local = [LocalChapter(f'chapter-{i:04d}.xhtml', ch.title) for i, ch in enumerate(book.chapters, 1)]
    by_filename = {ch.filename: entry.filename for ch, entry in zip(book.chapters, local)}
    by_url = {urldefrag(ch.url)[0]: entry.filename for ch, entry in zip(book.chapters, local)}
    source_anchors = {}
    blank = set()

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
        soup = parse_chapter_html(raw)
        # Record source targets before extraction so lost targets remain validation errors.
        source_anchors[entry.filename] = {
            value for node in soup.find_all(True)
            for value in (node.get('id'), node.get('xml:id'), node.get('name') if node.name == 'a' else None)
            if value
        }
        container = soup.find(id='sbo-rt-content') or soup.body
        if not ch.images and is_blank_chunk(container):
            progress(f'Skipping {ch.filename!r}: the book serves it as an empty page.')
            blank.add(entry.filename)
            continue
        if not container or not (container.get_text(strip=True) or container.find(['img', 'svg'])):
            wrapper = 'sbo-rt-content' if soup.find(id='sbo-rt-content') is not None else 'body'
            tags = sorted({node.name for node in container.find_all(True)}) if container else []
            structure = ', '.join(tags[:20]) or 'none'
            raise Error(f'Chapter {ch.filename!r} had no readable content '
                        f'(container: {wrapper if container else "missing"}; elements: {structure}).')
        if container.name == 'body':
            container.name = 'div'  # Preserve body IDs/classes on a valid content wrapper.
        for image in container.find_all('img'):
            srcset = image.get('srcset')
            if not srcset and image.parent.name == 'picture':
                source = image.parent.find('source', srcset=True)
                srcset = source.get('srcset') if source else None
            candidate = responsive_image(srcset) if srcset else None
            if candidate:
                image['src'] = candidate
            if not image.get('src'):
                raise Error('A required image is missing its source.')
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
        for node in [container] + list(container.find_all(True)):
            if node.decomposed:
                continue
            if node.name in {'script', 'iframe', 'object', 'embed', 'form', 'base', 'link'} or (node.name == 'source' and node.parent.name == 'picture'):
                node.decompose()
                continue
            if node.name == 'a' and node.get('name'):
                if not node.get('id'):
                    node['id'] = node['name']
                elif node['id'] != node['name']:
                    alias = soup.new_tag('span', id=node['name'])
                    node.insert_before(alias)
                del node['name']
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
                if ref.startswith('//'):
                    ref = 'https:' + ref
                    node['href'] = ref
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
                    elif Path(urlsplit(ref).path).suffix.lower() not in {'.html', '.xhtml', '.htm', ''}:
                        node['href'] = resource(ref)
                    else:
                        raise Error('A book link points to a missing chapter.')
        for img in ch.images:
            resource(img)
        body = container.decode_contents(formatter='minimal') if container.name == 'body' else container.decode(formatter='minimal')
        (root / entry.filename).write_text(xhtml(entry.title, body, head, book.language), encoding='utf-8')

    kept = [entry for entry in local if entry.filename not in blank]
    if not kept:
        raise Error('A chapter had no readable content.')
    # Links to a left-out page go to the next chapter, or the previous one at the end of the book.
    replacement = {}
    for index, entry in enumerate(local):
        if entry.filename in blank:
            following = [e for e in local[index + 1:] if e.filename not in blank]
            replacement[entry.filename] = (following or [e for e in local[:index] if e.filename not in blank][-1:])[0].filename

    def source_link_fallback(ref, document):
        parts = urlsplit(ref)
        if not parts.scheme and not parts.netloc and parts.path in replacement:
            return replacement[parts.path]
        if parts.scheme or parts.netloc or not parts.fragment:
            return ref
        target = parts.path or document
        fragment = unquote(parts.fragment)
        if target not in source_anchors or fragment in source_anchors[target]:
            return ref
        key = (document, target, fragment)
        if key not in warned:
            warned.add(key)
            progress(f'Warning: {source_names.get(document, document)!r} links to missing source anchor '
                     f'{source_names[target] + "#" + fragment!r}; using the chapter start.')
        return parts._replace(fragment='').geturl() or target

    source_names = {entry.filename: ch.filename for ch, entry in zip(book.chapters, local)}
    warned = set()

    for entry in kept:
        path = root / entry.filename
        soup = parse_chapter_xml(path.read_text(encoding='utf-8'))
        changed = False
        for node in soup.find_all(['a', 'area'], href=True):
            ref = source_link_fallback(node['href'], entry.filename)
            if ref != node['href']:
                node['href'] = ref
                changed = True
        if changed:
            path.write_text(str(soup), encoding='utf-8')

    def navigation(items):
        result = []
        for item in items:
            ref = item.get('reference_id') or item.get('href') or ''
            if item.get('fragment') and ref:
                ref = urldefrag(ref)[0] + '#' + item['fragment'].lstrip('#')
            target = chapter_link(ref) if ref else None
            children = navigation(item.get('children', []))
            if ref and not target:
                raise Error('Table of contents points to a missing chapter.')
            if target:
                target = source_link_fallback(target, 'Table of contents')
            result.append({'title': item.get('title') or 'Contents', 'href': target, 'children': children})
        return result
    toc = navigation(book.toc) if book.toc else [{'title': c.title, 'href': c.filename, 'children': []} for c in kept]
    page = cover_page_image(root, kept[0].filename)
    layered = positioned_cover(parse_chapter_xml((root / kept[0].filename).read_text()))
    cover = None
    if book.cover_url:
        # An optional SVG may fail after registering nested assets. Only commit complete art.
        artwork = ResourceStore(client, root, progress)
        artwork.names.update(store.names)
        artwork.resources.update(store.resources)
        try:
            candidate = urldefrag(artwork.fetch(urljoin('https://learning.oreilly.com/', book.cover_url)))[0]
            if artwork.resources.get(candidate, '').startswith('image/'):
                store.resources.update(artwork.resources)
                cover = candidate
        except Error:
            progress('Publisher cover unavailable. Looking for embedded artwork…')
    if page and (not cover or (root / page).stat().st_size > (root / cover).stat().st_size):
        cover = page
    if not cover and layered:
        image = layered.select_one('.pf .bi.x0.y0').get('src')
        if store.resources.get(image, '').startswith('image/'):
            cover = image
    if not cover:
        progress('No cover art found. Creating a title cover…')
        cover = title_cover(book, root)
        store.resources[cover] = 'image/svg+xml'
    return PreparedBook(book, root, kept, store.resources, toc, cover, bool(page or layered))
