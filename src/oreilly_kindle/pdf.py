"""Optional PDF rendering with strictly local resource access."""
import html
from importlib.resources import files
import logging
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup

from .content import PreparedBook, css_transform, positioned_cover
from .epub import navigation_html
from .errors import Error


def check_pdf_support() -> None:
    try:
        import weasyprint
        import pypdf
    except (ImportError, OSError):
        raise Error('PDF support unavailable. Run uv sync --extra pdf and install native Pango libraries; see README.') from None


def fixed_page_size(book: PreparedBook) -> str | None:
    """Recognize uniform pdf2htmlEX pages and use their screen coordinates."""
    if not book.chapters:
        return None
    first = BeautifulSoup((book.root / book.chapters[0].filename).read_text(), 'xml')
    if not first.select_one('#sbo-rt-content #pdf-main .pdf-page .pf.w0.h0'):
        return None
    dimensions = {}
    for name, mime in book.resources.items():
        if mime != 'text/css':
            continue
        css = (book.root / name).read_text()
        for key, prop in [('w0', 'width'), ('h0', 'height')]:
            match = re.search(rf'#sbo-rt-content\s+\.{key}\s*\{{\s*{prop}:\s*(\d+(?:\.\d+)?px)', css)
            if match:
                dimensions[key] = match[1]
        if len(dimensions) == 2:
            return dimensions['w0'] + ' ' + dimensions['h0']
    return None


def combined_html(book: PreparedBook, *, page_size: str | None = None) -> str:
    names = {ch.filename: Path(ch.filename).stem for ch in book.chapters}
    def target(ref, current=''):
        parts = urlsplit(ref)
        name = parts.path or current
        if name in names:
            return '#' + names[name] + ('--' + unquote(parts.fragment) if parts.fragment else '')
        return ref

    def nav(items):
        return [{'title':item['title'], 'href':target(item['href']) if item['href'] else None,
                 'children':nav(item['children'])} for item in items]
    head = []
    chapters = []
    front = None
    for ch in book.chapters:
        soup = BeautifulSoup((book.root / ch.filename).read_text(), 'xml')
        ident = names[ch.filename]
        page = positioned_cover(soup) if page_size and not chapters else None
        for node in soup.find_all(True):
            # HTML ignores the closing slash in XHTML like <span/>, nesting later siblings.
            if node.is_empty_element and node.name not in {
                'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
                'link', 'meta', 'param', 'source', 'track', 'wbr',
            }:
                node.can_be_empty_element = False
            if node.get('id'):
                node['id'] = ident + '--' + node['id']
            for attr in ('href', 'xlink:href'):
                if node.get(attr):
                    node[attr] = target(node[attr], ch.filename)
            for attr in ('fill', 'stroke', 'filter', 'clip-path', 'mask', 'marker-start', 'marker-mid', 'marker-end'):
                if node.get(attr) and 'url(' in node[attr]:
                    node[attr] = css_transform(node[attr], lambda ref: target(ref, ch.filename) if ref.startswith('#') else ref)
            if node.get('style'):
                node['style'] = css_transform(node['style'], lambda ref: target(ref, ch.filename) if ref.startswith('#') else ref)
        head.extend(str(node) for node in soup.head.find_all(['style', 'link']))
        heading = None if soup.body.find('h1') else soup.body.find(['h2', 'h3', 'h4', 'h5', 'h6'])
        if heading and ' '.join(heading.get_text().split()) == ' '.join(ch.title.split()):
            heading.name = 'h1'  # Promote the book's own title heading instead of adding a duplicate.
        body = soup.body.decode_contents()
        if page:
            # The chapter keeps its original anchors. The front copy must not repeat them.
            for node in [page, *page.select('[id]')]:
                node.attrs.pop('id', None)
            front = str(page)
        if not page_size and not soup.body.find('h1'):
            body = '<h1>' + html.escape(ch.title) + '</h1>' + body
        label = f' data-title="{html.escape(ch.title, quote=True)}"' if page_size else ''
        chapters.append(f'<section class="chapter" id="{ident}"{label}>{body}</section>')
    style = files('oreilly_kindle').joinpath('styles/print.css').read_text()
    # Restore the shared selector once, keeping individual chapter anchors unique.
    if page_size:
        style += f'''
        @page fixed {{ size: {page_size}; margin: 0; @bottom-center {{ content: none }} }}
        .chapter {{ page: fixed; bookmark-level: 1; bookmark-label: attr(data-title) }}
        .pdf-page {{ break-after: page }}
        '''
        if front:
            style += '.pdf-page { page: fixed }'
    if not front and book.cover:
        front = '<section class="cover"><img src="' + html.escape(book.cover, quote=True) + '" alt="Cover"/></section>'
    if not front:
        front = ('<section class="cover"><h1>' + html.escape(book.source.title) + '</h1><p>'
                 + html.escape(', '.join(book.source.authors)) + '</p></section>')
    body_tag = '<body id="sbo-rt-content">' if page_size else '<body>'
    return ('<!DOCTYPE html><html lang="' + html.escape(book.source.language, quote=True) + '"><head><meta charset="utf-8"/>'
            '<title>' + html.escape(book.source.title) + '</title><meta name="author" content="' + html.escape(', '.join(book.source.authors), quote=True) + '"/>'
            + ''.join(dict.fromkeys(head)) + '<style>' + style + '</style></head>' + body_tag + front
            + '<section class="contents"><h1>Contents</h1>' + navigation_html(nav(book.toc)) + '</section>'
            + ''.join(chapters) + '</body></html>')


def local_fetcher(root: Path):
    from weasyprint.urls import URLFetcher, FatalURLFetchingError
    root = root.resolve()
    class LocalFetcher(URLFetcher):
        def __init__(self):
            super().__init__(allowed_protocols={'file', 'data'}, allow_redirects=False, fail_on_errors=True)

        def fetch(self, url, headers=None):
            parsed = urlsplit(url)
            if parsed.scheme == 'file':
                path = Path(unquote(parsed.path)).resolve()
                if parsed.netloc or not path.is_relative_to(root) or not path.is_file():
                    raise FatalURLFetchingError('PDF resource is outside the prepared book.')
            elif parsed.scheme != 'data':
                raise FatalURLFetchingError('PDF rendering cannot fetch remote resources.')
            return super().fetch(url, headers)
    return LocalFetcher()


def write_pdf(book: PreparedBook, target: Path) -> None:
    check_pdf_support()
    from weasyprint import HTML
    errors = []
    class Capture(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.ERROR:
                errors.append(record.getMessage())
    handler = Capture()
    logger = logging.getLogger('weasyprint')
    logger.addHandler(handler)
    try:
        page_size = fixed_page_size(book)
        HTML(string=combined_html(book, page_size=page_size),
             media_type='screen' if page_size else 'print',
             base_url=book.root.resolve().as_uri() + '/',
             url_fetcher=local_fetcher(book.root)).write_pdf(target)
        if errors:
            raise Error('PDF renderer could not render a required resource; export stopped.')
    except Error:
        raise
    except Exception:
        raise Error('PDF rendering failed; check native dependencies and book resources.') from None
    finally:
        logger.removeHandler(handler)


def validate_pdf(path: Path) -> None:
    try:
        from pypdf import PdfReader
        reader = PdfReader(path, strict=True)
        if not reader.pages or not any(page.extract_text().strip() for page in reader.pages):
            raise Error('Generated PDF has no searchable text.')
    except Error:
        raise
    except Exception:
        raise Error('Generated PDF failed validation.') from None
