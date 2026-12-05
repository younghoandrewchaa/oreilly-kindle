# O'Reilly Kindle CLI design

Status: approved by the user on 2026-12-04. Cookie setup documentation and a small retrieval helper requested with approval.

## Intent

Build a standalone terminal tool that downloads a book available through the user's paid O'Reilly account and creates local EPUB and/or PDF files for personal reading on a Kindle Scribe. The user chose a smaller new project, using the separate `oreilly-ingest` repository as reference, and a terminal interface.

First acceptance book: `https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html`. A chapter URL selects the whole book, with identifier `0131177052`.

## Approaches

1. Adapt oreilly-ingest: fastest reuse of its web interface and plugin system, but retains unrelated AI export features and maintenance surface.
2. New focused CLI: selected by the user. Reference the existing retrieval and packaging logic, while keeping only whole-book EPUB/PDF output. Costs some implementation work but fits the desired terminal workflow.

## Proposed interface

```sh
oreilly-kindle download BOOK_URL --cookies /path/to/cookies.json
oreilly-kindle download BOOK_URL --cookies /path/to/cookies.json --format pdf
oreilly-kindle download BOOK_URL --cookies /path/to/cookies.json --format both --output ~/Books
```

EPUB is the default. Accept an O'Reilly book URL, chapter URL, or bare book identifier. Preserve leading zeroes. Default output directory is `./books`. Explicit output and cookie options are ordinary filesystem paths and support spaces.

Print book title, chapter/asset progress, and final absolute file paths. Errors go to stderr and produce a nonzero exit code. Provide normal `--help` and installation instructions. No server or browser interface.

## Authentication and retrieval

Use an explicit JSON cookie file containing a name/value object, compatible with the reference project. Never automatically discover or read browser credential stores. Do not commit cookies, print them, or copy them into generated files. An existing reference-project cookie file can be passed explicitly by the user.

Provide `oreilly-kindle login --cookies PATH` as an optional helper: open a fresh visible browser context, let the user sign in directly to O'Reilly, and after explicit terminal confirmation export only O'Reilly session cookies to the supplied path. Do not inspect existing browser profiles or collect passwords. Use an ephemeral browser context and remove its local state on exit. Save cookies with owner-only permissions and refuse replacement without `--overwrite`. Document helper installation and usage, manual cookie creation, expiry/refresh, and exclusion from version control in README. Helper dependencies remain optional. No automatic login or challenge solving is introduced.

Reuse knowledge of the reference's metadata, chapter, table-of-contents, and asset endpoints as an observed implementation, not a supported public API guarantee. Fetch metadata, paginate chapter listings, determine reading order from the spine when available and otherwise TOC/list order, then retrieve HTML and resources through the supplied session. Match reference transport behavior where necessary for the user's authenticated requests. Authentication rejection or a challenge stops with an actionable message; no challenge-solving or DRM removal.

Rate-limit requests, set timeouts, and retry only bounded transient failures. Restrict credential-bearing requests to O'Reilly hosts and validate redirects. Fetch third-party resources only without session credentials. Reject unsafe output paths from remote filenames. Fail clearly when required chapters or referenced assets cannot be retrieved; never silently report an incomplete export as successful.

## Output behavior

Both formats use the same downloaded source, so `--format both` downloads once. Preserve text, code indentation, images, tables, notes, and chapter/fragment links where representable. Include title, available author metadata, cover if provided, language, and a usable TOC.

EPUB: valid EPUB 3 with ordered spine, navigation, correct media types, local resource references and no network requirement for reading. Intended for Kindle delivery using an appropriate conversion/import workflow; raw EPUB USB compatibility is not assumed. No automatic Amazon upload or email sending.

PDF: searchable text, bookmarks and clickable TOC, legible monochrome code and figures, conservative margins, and an explicit print layout aimed at the Scribe. The builder chooses dimensions and typography and documents them; fixed layout may need zoom for wide code or tables. Do not promise exact reproduction of publisher pages or Kindle annotation behavior.

Write to a temporary staging directory, validate output before publishing, then atomically place final files into the destination. Existing output must not be overwritten without `--overwrite`. For `both`, validate both before publishing; if a final move fails after one file is published, report exactly what exists rather than claiming all-or-nothing completion. Clean staging files on failure and cancellation. Persistent download resume/cache is out of scope for v1.

## Structure and implementation choices

Proposed by the assistant: Python 3.11+, a standard Python package and installed command entry point. Small modules for CLI, authenticated transport, source retrieval/model, resource rewriting, EPUB packaging, and PDF rendering. Avoid the reference's plugin kernel, web server, AI formats, search, translations UI, and token/chunking features.

PDF support is an optional dependency, so EPUB installation/use does not require native rendering libraries. If PDF support is missing, reject a PDF/both request before downloading and explain installation. The builder chooses exact dependencies after consulting current documentation. Prefer existing reliable parsers/renderers to custom HTML or PDF engines. Retain the MIT notice and attribution for any copied or adapted reference code.

## Verification and acceptance

Use offline fixtures for meaningful coverage of input parsing, chapter ordering, pagination, resource resolution, anchors, duplicate asset filenames, rejected unsafe paths, authentication failures and incomplete downloads. Validate generated EPUB container/manifest/spine/navigation and resolve internal links. Render a fixture PDF and visually inspect pages for readable code, images and TOC. Check successful and failed command exit behavior and overwrite protection.

Attempt the user's first book as a live acceptance check only when they explicitly supply a cookie path/session for this new tool. Do not search for credentials during development. Without that session, report that live retrieval remains unverified. Kindle-device acceptance is a user check: generated files cannot establish delivery, on-device rendering or annotation compatibility.

## Goals, non-goals and limits

Success is a documented, installable local CLI producing complete readable files for the selected book, with evidence distinguishing offline validation from live/device checks. Poor code readability, broken links, missing content presented as success, and leaked credentials are failures.

No catalog crawling, bulk library mirroring, browser cookie extraction, automatic login, Kindle account integration, cloud service, DRM removal, or distribution workflow. Upstream endpoints may change. Personal use and a paid subscription are the user's stated context, not a claim that O'Reilly officially supports export.

## Decisions left to the builder

Exact package/library versions, internal types, transport implementation, timeout/retry values, fixture contents, validation tools, PDF typography, output naming conventions and developer tooling. Keep these choices proportional to a small personal CLI.
