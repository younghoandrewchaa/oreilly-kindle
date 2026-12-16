"""EPUB 3 packaging and self-contained reference validation."""
from datetime import datetime, timezone
import html
from pathlib import Path
import posixpath
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
import zipfile

from .content import PreparedBook, css_transform, xhtml
from .errors import Error
from .fixed_layout import epub_documents

OPF = 'http://www.idpf.org/2007/opf'
DC = 'http://purl.org/dc/elements/1.1/'
ET.register_namespace('', OPF)
ET.register_namespace('dc', DC)


def navigation_html(items: list[dict]) -> str:
    parts = []
    for item in items:
        label = html.escape(item['title'])
        if item['href']:
            label = f'<a href="{html.escape(item["href"], quote=True)}">{label}</a>'
        else:
            label = '<span>' + label + '</span>'
        children = navigation_html(item['children']) if item['children'] else ''
        parts.append('<li>' + label + children + '</li>')
    return '<ol>' + ''.join(parts) + '</ol>'


def write_epub(book: PreparedBook, target: Path) -> None:
    source = book.source
    documents, toc = epub_documents(book)
    package = ET.Element(f'{{{OPF}}}package', {'version':'3.0', 'unique-identifier':'book-id'})
    metadata = ET.SubElement(package, f'{{{OPF}}}metadata')
    ET.SubElement(metadata, f'{{{DC}}}identifier', {'id':'book-id'}).text = 'urn:orm:book:' + source.identifier
    ET.SubElement(metadata, f'{{{DC}}}title').text = source.title
    ET.SubElement(metadata, f'{{{DC}}}language').text = source.language
    for author in source.authors:
        ET.SubElement(metadata, f'{{{DC}}}creator').text = author
    if documents and all(document.fixed for document in documents):
        ET.SubElement(metadata, f'{{{OPF}}}meta', {'property': 'rendition:layout'}).text = 'pre-paginated'
        ET.SubElement(metadata, f'{{{OPF}}}meta', {'property': 'rendition:spread'}).text = 'none'
    ET.SubElement(metadata, f'{{{OPF}}}meta', {'property':'dcterms:modified'}).text = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    manifest = ET.SubElement(package, f'{{{OPF}}}manifest')
    spine = ET.SubElement(package, f'{{{OPF}}}spine')
    ET.SubElement(manifest, f'{{{OPF}}}item', {'id':'nav', 'href':'nav.xhtml', 'media-type':'application/xhtml+xml', 'properties':'nav'})
    for document in documents:
        ident = Path(document.filename).stem
        attrs = {'id':ident, 'href':document.filename, 'media-type':'application/xhtml+xml'}
        text = document.html
        if '<svg' in text:
            attrs['properties'] = 'svg'
        ET.SubElement(manifest, f'{{{OPF}}}item', attrs)
        spine_attrs = {'idref':ident}
        if document.fixed:
            spine_attrs['properties'] = 'rendition:layout-pre-paginated rendition:page-spread-center'
        ET.SubElement(spine, f'{{{OPF}}}itemref', spine_attrs)
    for i, (name, mime) in enumerate(book.resources.items()):
        attrs = {'id':f'asset-{i}', 'href':name, 'media-type':mime}
        if name == book.cover:
            attrs['properties'] = 'cover-image'
        ET.SubElement(manifest, f'{{{OPF}}}item', attrs)
    nav = xhtml('Contents', '<nav epub:type="toc" id="toc"><h1>Contents</h1>' + navigation_html(toc) + '</nav>', language=source.language)
    container = '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        archive.writestr('META-INF/container.xml', container)
        archive.writestr('OEBPS/content.opf', ET.tostring(package, encoding='utf-8', xml_declaration=True))
        archive.writestr('OEBPS/nav.xhtml', nav)
        for document in documents:
            archive.writestr('OEBPS/' + document.filename, document.html)
        for name in book.resources:
            archive.write(book.root / name, 'OEBPS/' + name)


def validate_epub(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if archive.namelist()[0] != 'mimetype' or archive.read('mimetype') != b'application/epub+zip' or archive.getinfo('mimetype').compress_type != zipfile.ZIP_STORED:
                raise Error('Invalid EPUB mimetype entry.')
            package = ET.fromstring(archive.read('OEBPS/content.opf'))
            ET.fromstring(archive.read('META-INF/container.xml'))
            items = package.findall(f'{{{OPF}}}manifest/{{{OPF}}}item')
            ids = {i.attrib['id'] for i in items}
            if len(ids) != len(items) or not any('nav' in i.get('properties', '').split() for i in items):
                raise Error('Invalid EPUB manifest/navigation.')
            for ref in package.findall(f'{{{OPF}}}spine/{{{OPF}}}itemref'):
                if ref.get('idref') not in ids:
                    raise Error('EPUB spine references a missing chapter.')
            trees = {}
            for name in names:
                if name.endswith(('.xhtml', '.svg')):
                    trees[name] = ET.fromstring(archive.read(name))
            def check(ref, document, *, external_links=False):
                if not ref:
                    return ref
                parts = urlsplit(ref)
                if parts.scheme in {'data', 'mailto', 'tel'} or (external_links and parts.scheme in {'https','http'}):
                    return ref
                if parts.scheme or parts.netloc:
                    raise Error('EPUB still depends on a remote resource.')
                target = posixpath.normpath(posixpath.join(posixpath.dirname(document), unquote(parts.path))) if parts.path else document
                if target not in names:
                    raise Error('EPUB references a missing local file.')
                if parts.fragment and target in trees:
                    found = any(e.get('id') == unquote(parts.fragment) or e.get('{http://www.w3.org/XML/1998/namespace}id') == unquote(parts.fragment) for e in trees[target].iter())
                    if not found:
                        raise Error(
                            f'EPUB references a missing chapter anchor: '
                            f'{document!r} links to {target + "#" + unquote(parts.fragment)!r}.'
                        )
                return ref
            for item in items:
                check(item.attrib['href'], 'OEBPS/content.opf')
            for name, tree in trees.items():
                for node in tree.iter():
                    tag = node.tag.rsplit('}', 1)[-1]
                    for attr in ['href','src','poster','{http://www.w3.org/1999/xlink}href']:
                        if node.get(attr):
                            check(node.get(attr), name, external_links=tag in {'a', 'area'})
                    if node.get('style'):
                        css_transform(node.get('style'), lambda ref: check(ref, name))
                    if tag == 'style' and node.text:
                        css_transform(node.text, lambda ref: check(ref, name))
            for name in names:
                if name.endswith('.css'):
                    css_transform(archive.read(name).decode(), lambda ref: check(ref, name))
    except (ET.ParseError, KeyError, ValueError, zipfile.BadZipFile):
        raise Error('Generated EPUB failed XML/container validation.') from None
