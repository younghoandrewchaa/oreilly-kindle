# Verification and implementation decisions

Verified on 2026-12-04 with Python 3.14.2 on macOS.

## Evidence

- `python -m unittest discover -s tests -v`: 37 tests passed.
- Editable installation and wheel build succeeded; packaged `styles/print.css` is included.
- `python -m pip check`: no broken requirements.
- CLI entry-point and download help ran successfully.
- Fixture EPUB passed XML/container, manifest, spine, navigation, resource and fragment validation.
- Fixture PDF passed searchable-text/page/bookmark checks. All four pages were rendered with Poppler and visually inspected; the final parser changes were followed by regeneration and a fresh content-page inspection.
- One independent whole-change review identified nine important issues. Regression tests first reproduced the issues, then passed after fixes: separate TOC fragments, responsive images, external/linked-image URLs, body/named anchors, SVG foreign content, HTML masquerading as an image, CAPTCHA prose, DNS/proxy enforcement, and publication reporting. Resource progress was also added because the approved spec requires it. SVG fragment references in combined PDFs received a further failing/passing regression within that fix pass.
- No deferred review findings remain.

## Decisions made during execution

| Decision | Reason | Practical limit or cost if wrong |
| --- | --- | --- |
| Work in a new standalone repository on `feat/cli` without an additional worktree. | There was no existing product checkout to protect; the reference repository remains separate. | No shared branch or integration target exists yet; work remains local. |
| Use Python venv and verified local PyPI wheels for this environment's install checks. | uv panicked under the sandbox and pip DNS access was restricted; approved curl downloads worked. All downloaded wheel SHA-256 hashes matched PyPI metadata. | The normal internet-based pip installation path still depends on the user's network. |
| Allow pypdf 6.x and 7.x; use WeasyPrint 70.x. | Current installed/verified versions are pypdf 7.2.0 and WeasyPrint 70.0. The renderer uses the verified 70.x fetcher API. | pypdf 6.x is permitted but was not separately exercised here. |
| Use tinyhtml5 for core chapter parsing. | HTML5 foreign-content parsing preserves SVG namespaces and case-sensitive geometry attributes. | Adds one small parser dependency to EPUB installations. |
| Leave live account/spine compatibility unverified. | No session was supplied, and development never discovered or read existing credential files. | The actual reader endpoints or spine response may require an adjustment after the user signs in. |
| Leave actual Kindle delivery, rendering and annotation to a device check. | No Kindle device or Amazon integration was part of this implementation. | Fixture validation cannot guarantee on-device rendering or handwriting behaviour. |
| Use the built-in EPUB validator because external EPUBCheck was unavailable. | XML, metadata structure and internal reading references can be checked locally. | Full external EPUB conformance may reveal additional issues. |

## Checks that need the user's account/device

1. Install the helper browser and run `oreilly-kindle login --cookies PATH`; sign in directly and type `save` in the terminal.
2. Export the acceptance book with `--format both`.
3. Check the generated book's reading order, figures and representative code, then send it to the Scribe using Amazon's documented workflow.

Do not send the cookie file to the agent or put it into version control. A local path is sufficient for an explicitly authorized live run in a later session.


## Missing source anchors (2026-12-05)

The user's diagnostic for book `0131177052` confirmed two links in `ch11.html` to `ch13.html#ch13sec1lev1`, with that target absent from the original `ch13.html`. The nearby-target report contained only `ch13`; the exporter had not removed the requested target.

Chapter and contents links to targets absent from source now fall back to the chapter start with a warning. Source IDs are collected before extraction, so valid targets lost during extraction still fail validation. Missing resources and chapters remain fatal. The EPUB validator also reports the source document and exact missing target.

Verification: 42 offline tests pass, including fallback warnings, valid-link preservation, contents fallback, extraction-loss rejection and strict EPUB validation. Live reproduction from this environment remains blocked by network restrictions; the source evidence came from the user's diagnostic output.
