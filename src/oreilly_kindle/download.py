"""Stage, validate and publish whole-book exports."""
import os
from pathlib import Path
import re
import tempfile
from typing import Callable

from .auth import check_session, session_cookies
from .content import prepare_book, parse_chapter_html
from .epub import write_epub, validate_epub
from .errors import Error
from .source import fetch_book
from .transport import Client


def download(book_id: str, *, jwt: str, output: Path, format: str,
             overwrite: bool, progress: Callable[[str], None],
             on_authenticated: Callable[[], None] | None = None,
             choose_pdf_derived_format: Callable[[], str] | None = None) -> list[Path]:
    if format not in {'epub', 'pdf', 'both'}:
        raise Error('Choose epub, pdf or both.')
    if format in {'pdf', 'both'}:
        from .pdf import check_pdf_support
        check_pdf_support()
    cookies = session_cookies(jwt)
    check_session(cookies)
    output = output.expanduser().resolve()
    with Client(cookies) as client:
        progress('Reading book metadata…')
        try:
            book = fetch_book(client, book_id)
        except (KeyError, TypeError, ValueError):
            raise Error('Unexpected reader metadata structure; upstream endpoints may have changed.') from None
        if on_authenticated is not None:
            on_authenticated()
        progress(book.title)
        chapter_data = {}
        if choose_pdf_derived_format is not None and format == 'epub':
            first = book.chapters[0]
            chapter_data[first.url] = client.get_bytes(first.url)
            if parse_chapter_html(chapter_data[first.url]).select('#pdf-main .pf'):
                format = choose_pdf_derived_format()
                if format not in {'epub', 'pdf', 'both'}:
                    raise Error('Choose epub, pdf or both.')
                if format in {'pdf', 'both'}:
                    from .pdf import check_pdf_support
                    check_pdf_support()
        stem = re.sub(r'[^\w .-]', '_', book.title, flags=re.UNICODE).strip(' .')[:120].rstrip(' ._') or 'book'
        formats = ['epub', 'pdf'] if format == 'both' else [format]
        destinations = [output / f'{stem}.{ext}' for ext in formats]
        if not overwrite and any(path.exists() or path.is_symlink() for path in destinations):
            raise Error('Output already exists; use --overwrite to replace it.')
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.oreilly-kindle-', dir=output) as tmp:
            stage = Path(tmp)
            prepared = prepare_book(book, client, stage / 'content', progress, chapter_data=chapter_data)
            # Validate the shared resource graph for PDF-only exports as well.
            progress('Validating EPUB structure and links…')
            write_epub(prepared, stage / 'book.epub')
            validate_epub(stage / 'book.epub')
            if format in {'pdf', 'both'}:
                from .pdf import write_pdf, validate_pdf
                progress('Rendering PDF…')
                write_pdf(prepared, stage / 'book.pdf')
                validate_pdf(stage / 'book.pdf')
            published = []
            try:
                for ext, destination in zip(formats, destinations):
                    source = stage / f'book.{ext}'
                    if overwrite:
                        os.replace(source, destination)
                    else:
                        # link() is atomic and refuses an existing target, including symlinks.
                        os.link(source, destination)
                    published.append(destination)
            except OSError:
                detail = ', '.join(str(p) for p in published) if published else 'none'
                raise Error('Could not publish all requested files. Published: ' + detail + '. Check space, permissions or existing files.') from None
            return published
