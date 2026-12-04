# O'Reilly Kindle CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Deliver a local URL-to-EPUB/PDF terminal tool and a documented session-cookie helper.

**Architecture:** A small Python package retrieves a book once, builds a local resource graph, and exports validated files from staging. Optional browser and PDF dependencies keep the default EPUB installation small. CLI commands coordinate these modules without a plugin framework.

**Tech Stack:** Python 3.11+, argparse, dataclasses, XML/ZIP standard library; Beautiful Soup/lxml for HTML, tinycss2 for CSS rewriting, curl-cffi for authenticated transport; optional WeasyPrint for PDF and Playwright for interactive login. Verify current library documentation before using library-specific APIs.

**Spec:** `docs/superpowers/specs/2026-12-04-oreilly-kindle-design.md`

## Global Constraints

- Python 3.11+; new project at `/Users/youngho/github/oreilly-kindle`.
- EPUB default; PDF optional; `both` downloads once; whole-book exports only.
- Preserve leading zeroes in book identifiers; default destination `./books`.
- Explicit cookie path; no credential discovery, logging, or automatic login.
- Cookie helper uses a fresh visible context with user-driven login, not existing browser profiles.
- No challenge-solving, DRM removal, catalog crawling, Amazon uploads or email sending.
- Authenticate only to validated O'Reilly hosts; reject unsafe remote paths and redirects.
- Required content/resource failures must stop export; validate before publication.
- No overwrite without `--overwrite`; clean staging on failure and cancellation.
- Retain MIT attribution for copied/adapted reference code.
- Do not access a live account without an explicitly supplied cookie path/session.

## Review Focus

- Chapter URL containing query/fragment still selects the correct whole book; Task 1 tests this.
- Off-site redirects and asset hosts must never receive cookies; Task 2 tests this.
- Same-basename images and nested CSS imports remain distinct and local; Task 3 tests this.
- Login cancellation, EOF and existing cookie file leave no credentials or partial file; Task 1 tests this.
- Disk failure during final publication reports published paths accurately; Task 5 tests this.

---

### Task 1: CLI package and cookie setup

**Files:** `pyproject.toml`, `.gitignore`, `LICENSE`, `README.md`, `src/oreilly_kindle/{__init__,__main__,cli,auth,errors}.py`, `tests/test_cli_auth.py`.

**Interfaces:** `parse_book_id(value: str) -> str`; `load_cookies(path: Path) -> dict[str, str]`; `login(path: Path, *, overwrite: bool = False) -> None`; `main(argv: list[str] | None = None) -> int`; shared `Error` exception.

- [x] Write tests for chapter URL `0131177052/pre04.html?x=1#anchor`, bare ISBN, rejected foreign host, malformed/empty cookie JSON and secret-free errors. Add helper tests using a fake browser context: domain filtering, owner-only file, overwrite refusal, cancellation/EOF cleanup.
- [x] Run `python -m unittest discover -s tests -p test_cli_auth.py -v`; confirm missing implementation causes failure.
- [x] Consult current Playwright Python docs for visible ephemeral contexts and cookie export. Implement argparse `download`/`login`, optional dependency diagnostics and the explicit-confirmation helper. Export only cookies relevant to learning.oreilly.com; if duplicate applicable names have ambiguous scopes, fail rather than silently choose the wrong value. Save atomically with mode 0600. No token output.
- [x] Add packaging extras `pdf`, `login`, `dev`; README manual steps using browser developer tools to create a name/value JSON object with all relevant cookies, with placeholder-only example and `umask 077`. Explain refresh, optional helper browser installation, and session sensitivity.
- [x] Run the targeted tests and `python -m oreilly_kindle --help` after editable installation; require passing tests and both documented commands in help.
- [x] Initialize the standalone Git repository if needed, commit approved design, plan and Task 1 files; do not alter reference checkout.

### Task 2: Authenticated book retrieval

**Files:** `src/oreilly_kindle/{transport,source,models}.py`, `tests/test_source_transport.py`.

**Interfaces:** `Client(cookies: dict[str, str])`, `Client.get_bytes(url: str) -> bytes`, `Client.get_json(url: str) -> dict | list`, context-manager cleanup; dataclasses `Book(identifier, title, authors, language, cover_url, chapters, toc)`, `Chapter(filename, title, url, stylesheets, images)`; `fetch_book(client: Client, identifier: str) -> Book`.

- [x] Write offline fake-response tests for paginated lists, pagination cycles, spine ordering, absent-spine TOC fallback, empty/missing chapter content, 401/403 and transient retry exhaustion. Assert off-site requests/redirects receive no cookies, challenges stop, timeouts are bounded and errors contain no session values.
- [x] Run targeted unittest module; confirm failures before implementation.
- [x] Verify current curl-cffi request/session docs. Implement HTTPS/host/redirect checks, 30-second timeout, 0.5-second request spacing, up to three attempts for transient transport/429/5xx failures, and descriptive errors for authentication/challenges. Strip credentials for third-party requests; disallow local/private asset destinations. Disable ambient proxy credentials and avoid untrusted redirect URLs in error text.
- [x] Implement observed reference endpoint retrieval, metadata fallbacks, pagination with cycle checks and spine/TOC ordering. Do not depend on locally decoded JWT expiry to authorize retrieval.
- [x] Run targeted tests; require all pass; commit.

### Task 3: Local content and EPUB

**Files:** `src/oreilly_kindle/{content,epub}.py`, `tests/test_content_epub.py`, `tests/fixtures/book/*`.

**Interfaces:** `prepare_book(book: Book, client: Client, root: Path, progress: Callable[[str], None]) -> PreparedBook`; `PreparedBook` records local chapters, resources and normalized navigation; `write_epub(book: PreparedBook, target: Path) -> None`; `validate_epub(path: Path) -> None`.

- [x] Create a tiny multi-chapter offline fixture with code, table, image, cover, footnote, nested TOC, duplicate image basenames, CSS imports and font references. Write tests for cross-chapter fragments, unsafe paths, missing resources, cyclic CSS imports and stable reading order. Assert EPUB mimetype is first/uncompressed, manifest/spine/nav references resolve and no reading resource requires network access.
- [x] Run targeted unittest module; confirm failures.
- [x] Verify parser/CSS library APIs against current docs. Implement source-URL-to-local-name mapping using deterministic collision-resistant names, URL-aware HTML/CSS rewriting, removal of executable scripts, XHTML serialization, recursive resource collection and bounded cycle handling. Normalize footnote/internal book links rather than leaving reader-site URLs.
- [x] Implement EPUB 3 packaging with available metadata, cover, navigation and ordered spine. Validate XML and resource references before success.
- [x] Run targeted tests and an external EPUB validator when available; record any unavailable check explicitly; commit.

### Task 4: Optional Scribe-oriented PDF

**Files:** `src/oreilly_kindle/pdf.py`, `src/oreilly_kindle/styles/print.css`, `tests/test_pdf.py`.

**Interfaces:** `check_pdf_support() -> None`; `write_pdf(book: PreparedBook, target: Path) -> None`; `validate_pdf(path: Path) -> None`.

- [x] Read the PDF skill before artifact work. Write tests for optional-dependency error before download, combined chapter anchor namespaces, TOC targets, local assets and searchable code/text. Use the Task 3 fixture.
- [x] Run tests and confirm missing implementation fails.
- [x] Consult current WeasyPrint docs for local resource resolution and URL fetchers. Implement a local-only renderer fetcher, combined document with unique chapter/fragment IDs, TOC/bookmarks, cover and metadata. Use a 157 x 210 mm page, 12 mm margins, 11 pt body and 8.5 pt monospace; preserve indentation and wrap long code. Embed package CSS and document the layout choice.
- [x] Generate a fixture PDF; validate text/page count/bookmarks with a PDF inspector, render pages and visually inspect code, image, table and TOC. Fix layout defects; run targeted tests; commit.

### Task 5: End-to-end publication and documentation

**Files:** `src/oreilly_kindle/{download,cli}.py`, `tests/test_download.py`, `README.md`, plan checklist.

**Interfaces:** `download(book_id: str, *, cookies_path: Path, output: Path, format: str, overwrite: bool, progress: Callable[[str], None]) -> list[Path]`; CLI routes to this function and prints absolute paths.

- [x] Write offline end-to-end tests for EPUB default, both downloading once, PDF preflight, output directory with spaces, overwrite refusal, cleanup on chapter/asset failure and Ctrl-C, malformed input and stderr/exit codes. Inject final move failure and assert published paths are reported accurately.
- [x] Run targeted tests; confirm failures.
- [x] Implement staged generation/validation, deterministic title-plus-ID filenames, atomic per-file publication, no-clobber behavior and truthful partial-publication errors. Add cancellation handling and progress messages without secrets.
- [x] Complete README install/optional dependency instructions, login/manual cookie steps, first-book commands, output selection, limitations, attribution and manual Kindle delivery guidance verified against current Amazon documentation. Keep local files and explicit user delivery separate.
- [x] Run full offline tests, editable install/entry-point smoke checks, `git diff --check`, fixture EPUB validation and rendered PDF inspection. Live download remains unverified unless the user explicitly supplies credentials; never seek them in the reference checkout.
- [x] Obtain one independent whole-change review, resolve material findings, repeat only affected checks, commit and report commands plus any unverified live/device behavior.

## Self-review

All approved design sections map to tasks above. Cookie helper is the user's addition and remains optional. Fixtures validate meaningful book behavior without requiring credentials. Every Review Focus condition has an owning test. No implementation or dependency installation starts until the plan-review gate is satisfied.


## Execution result

Completed locally on `feat/cli`. The independent review produced nine important findings plus an asset-progress gap regraded against the spec; all were reproduced and fixed with regressions. Final suite: 37 passing tests. See `docs/verification.md` for evidence, decisions and remaining live/device checks.
