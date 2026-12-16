"""Package PDF-derived HTML as individual fixed pages, preserving navigation."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
import tinycss2

from .errors import Error


@dataclass
class EpubDocument:
    filename: str
    html: str
    fixed: bool = False


def screen_dimensions(css: str) -> dict[str, dict[str, float]]:
    """Extract the generated page-size classes, excluding print-only coordinates."""
    dimensions = {}
    def visit(rules):
        for rule in rules:
            if rule.type == 'at-rule' and rule.lower_at_keyword == 'media' and rule.content:
                media = tinycss2.serialize(rule.prelude).strip().lower()
                if media in {'screen', 'all'}:
                    visit(tinycss2.parse_rule_list(rule.content))
            if rule.type != 'qualified-rule':
                continue
            selector = tinycss2.serialize(rule.prelude).strip()
            match = re.fullmatch(r'(?:#sbo-rt-content\s+)?\.([wh][0-9a-f]+)', selector)
            if not match:
                continue
            for declaration in tinycss2.parse_declaration_list(rule.content):
                if declaration.type != 'declaration' or declaration.lower_name not in {'width', 'height'}:
                    continue
                values = [value for value in declaration.value if value.type != 'whitespace']
                if len(values) == 1 and values[0].type == 'dimension' and values[0].lower_unit in {'px', 'pt'}:
                    value = values[0].value * (96 / 72 if values[0].lower_unit == 'pt' else 1)
                    if value > 0:
                        dimensions.setdefault(match[1], {})[declaration.lower_name] = value
    visit(tinycss2.parse_stylesheet(css))
    return dimensions


def epub_documents(book):
    originals = [(chapter, (book.root / chapter.filename).read_text(encoding='utf-8'))
                 for chapter in book.chapters]
    # Ordinary EPUBs bypass parsing and rewriting entirely.
    if not any('id="pdf-main"' in text or "id='pdf-main'" in text for _, text in originals):
        return [EpubDocument(chapter.filename, text) for chapter, text in originals], book.toc
    documents = []
    targets = {}
    parsed = []
    sizes_by_stylesheet = {}
    for chapter, text in originals:
        soup = BeautifulSoup(text, 'xml')
        pages = soup.select('#pdf-main .pf')
        dimensions = {}
        if pages:
            for link in soup.find_all('link', href=True):
                path = book.root / unquote(link['href'])
                if path.suffix == '.css' and path.is_file():
                    if path not in sizes_by_stylesheet:
                        sizes_by_stylesheet[path] = screen_dimensions(path.read_text(encoding='utf-8'))
                    dimensions.update(sizes_by_stylesheet[path])
            for style in soup.find_all('style'):
                dimensions.update(screen_dimensions(style.get_text()))
        for index in range(len(pages) or 1):
            filename = f'{Path(chapter.filename).stem}-page-{index + 1:04d}.xhtml' if pages else chapter.filename
            document = deepcopy(soup) if pages else soup
            if pages:
                size = {}
                for name in pages[index].get('class', '').split():
                    size.update(dimensions.get(name, {}))
                if 'width' not in size or 'height' not in size:
                    raise Error(f'Cannot determine fixed page dimensions in {chapter.filename!r}.')
                for number, page in enumerate(document.select('#pdf-main .pf')):
                    if number != index:
                        page.decompose()
                for wrapper in document.select('.pdf-page'):
                    if not wrapper.select('.pf'):
                        wrapper.decompose()
                for meta in document.find_all('meta', attrs={'name': 'viewport'}):
                    meta.decompose()
                viewport = document.new_tag('meta', attrs={'name': 'viewport', 'content': f'width={size["width"]:g}, height={size["height"]:g}'})
                document.head.append(viewport)
                style = document.new_tag('style')
                style.string = ('html,body{margin:0!important;padding:0!important;'
                    '-webkit-text-size-adjust:none;text-size-adjust:none;overflow:hidden}'
                    '#sbo-rt-content,#pdf-main,.pdf-page{margin:0!important;padding:0!important;'
                    'width:100%!important;height:100%!important}'
                    '#sbo-rt-content .pf{margin:0!important;box-shadow:none!important}')
                document.head.append(style)
            targets.setdefault((chapter.filename, ''), filename)
            for node in document.find_all(True):
                for attribute in ('id', 'xml:id'):
                    if node.get(attribute):
                        targets.setdefault((chapter.filename, node[attribute]), filename)
            parsed.append((chapter.filename, filename, document, bool(pages)))

    def target(ref, original, current):
        parts = urlsplit(ref)
        if parts.scheme or parts.netloc:
            return ref
        destination = targets.get((unquote(parts.path) or original, unquote(parts.fragment)))
        if destination:
            fragment = '#' + parts.fragment if parts.fragment else ''
            return fragment if destination == current and fragment else destination + fragment
        return ref

    for original, filename, document, fixed in parsed:
        for node in document.find_all(True):
            for attribute in ('href', 'xlink:href'):
                if node.get(attribute):
                    node[attribute] = target(node[attribute], original, filename)
        documents.append(EpubDocument(filename, str(document), fixed))

    def navigation(items):
        return [dict(item, href=target(item['href'], '', '') if item['href'] else None,
                     children=navigation(item['children'])) for item in items]
    return documents, navigation(book.toc)
