# oreilly-kindle

A small terminal tool for exporting individual O'Reilly books to local EPUB or PDF for personal reading. Requires your own active subscription. O'Reilly does not officially support Kindle export; website changes can break retrieval. This tool does not remove DRM or solve browser challenges.

This project is independent and is not affiliated with, endorsed by, or sponsored by O'Reilly Media or Amazon. O'Reilly and Kindle are trademarks of their respective owners.

## Install

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and use Python 3.11 or newer. Run these commands from the project directory:

```sh
cd oreilly-kindle
uv sync --extra pdf
```

`uv` creates and manages `.venv`; shell activation is unnecessary.

Plain `uv sync` installs the core EPUB exporter. The `pdf` extra, declared in `pyproject.toml`, adds WeasyPrint and pypdf for PDF export. If you only need EPUB, use `uv sync` and `uv run oreilly-kindle download …`. See [uv's optional dependency documentation](https://docs.astral.sh/uv/concepts/projects/sync/#syncing-optional-dependencies).

The repository includes `uv.lock` to keep dependency versions consistent. Use `uv sync --locked --extra pdf` to install without updating the lockfile. Use `uv lock --upgrade` when you intentionally want dependency updates, then review and commit the changed lockfile.

## Get your session token

The tool authenticates with a single cookie, `orm-jwt`. You supply only its value, either at the prompt or with `--jwt`; the tool sends it as `orm-jwt`.

After book metadata is accepted, tokens with a known future expiry are saved in `~/.config/oreilly-kindle/session.json` (or under `$XDG_CONFIG_HOME`) with owner-only file permissions. Later downloads reuse the saved token and skip the token prompt, including after a content-processing failure. Expired or malformed saved tokens trigger the prompt again. O'Reilly still validates the session on each download; if it rejects a saved token before expiry, supply a fresh one with `--jwt`. Delete the session file to forget the saved token.

1. Sign in to `https://learning.oreilly.com/` in your usual browser and open a book.
2. Open Developer Tools. In Chrome/Edge use **Application → Storage → Cookies → https://learning.oreilly.com**. In Firefox use **Storage → Cookies**.
3. Copy the **value** of the `orm-jwt` cookie. It is HttpOnly, so `document.cookie` will not show it; use the developer-tools cookie table.

**The token grants access to your account.** Do not paste it into chat, commit it, or share it. A value passed with `--jwt` is visible in your shell history and to other local users through the process list; leave `--jwt` out to be asked for it instead. Session tokens expire; copy a fresh value if the tool reports an expired or rejected session.

## Download

Run the command without a book or token, and it asks for each in turn:

```console
$ uv run oreilly-kindle download
Book or chapter URL: https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html
orm-jwt cookie value (input hidden):
```

The link is checked before the token is requested. The token is not shown as you paste it and stays out of your shell history. Press Ctrl-D at either prompt to cancel.

For scripts, give both on the command line instead; the tool asks only for whichever is missing (using a saved unexpired token when available), and never prompts when input is not a terminal:

```sh
uv run --extra pdf oreilly-kindle download 'https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html' \
  --jwt 'YOUR_ORM_JWT_VALUE' --format both
```

A chapter URL exports the whole book. EPUB is the default; use `--format pdf` or `--format both`. Files go into `./books`; choose a directory with `--output ~/Books`. Each file is named after the book title, for example `Working Effectively with Legacy Code.epub`. Existing files, including another book with the same title, are protected unless you pass `--overwrite`.

When the first chapter contains PDF-derived page markup, an interactive download without `--format` asks: `This book is PDF-derived. Download it as PDF instead? [y/N]:`. Answer `y` for PDF, or press Enter to keep EPUB. Explicit format choices and non-interactive runs skip this prompt. EPUB exports preserve these pages as fixed-layout pages; books made entirely of these pages also retain their source page sizes in PDF. Ordinary reflowable books keep their existing layout.

The approved design and implementation plan are under `docs/superpowers/`.

### PDF support

PDF rendering uses WeasyPrint and native Pango libraries. On macOS, install the native libraries with Homebrew (`brew install pango`) if they are missing. If Python cannot find the libraries on Apple Silicon, start your shell with:

```sh
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}
```

On Intel Macs the Homebrew library directory is usually `/usr/local/lib`. See [WeasyPrint installation and troubleshooting](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) for your operating system. EPUB exports do not import or require the PDF renderer.

PDF pages use 157 × 210 mm dimensions, 12 mm margins, 11 pt body text and 8.5 pt code, with searchable text, page numbers, bookmarks and a clickable contents page. This is a reading layout, not a reproduction of the publisher's pagination. Very wide tables/code may still need zoom. EPUB preserves publisher styles and reflows with the reader's font settings.

## Read on Kindle Scribe

On macOS, open Google Chrome in the profile signed in to Amazon UK. Enable **View → Developer → Allow JavaScript from Apple Events**. This lets apps with Chrome automation access run scripts in web pages. You can disable it again after sending. Allow macOS to control Chrome if prompted.

```sh
uv run oreilly-kindle download --send-to-kindle
uv run --extra pdf oreilly-kindle download --format pdf --send-to-kindle
```

The flag opens a new tab, attaches the generated file and clicks **Send** using Amazon’s current settings. With `--format both` it submits both files together. Leave the tab open and check Amazon’s status for delivery. If the page changes, sign-in is required or the controls are unclear, the command may time out. Check the tab before sending manually to avoid duplicates. Local files remain available.

For manual upload or to choose settings, omit the flag. Open [Amazon Send to Kindle](https://www.amazon.co.uk/sendtokindle) yourself and upload the generated EPUB or PDF. EPUB is converted for Kindle reading; copying a raw EPUB over USB is not the intended workflow. For PDF annotation, use Send to Kindle and preserve the original/fixed layout when that option is available. Annotation support varies with device and firmware.

Amazon documents [supported document types](https://digprjsurvey.amazon.co.uk/csad/help/node/G5WYD9SAF7PGXRNA) and [Scribe note support](https://digprjsurvey.amazon.co.uk/csad/help/node/TNtSm13k3txFI4EvDV). The CLI does not read or save Amazon cookies.

## Behaviour and troubleshooting

- If search and book metadata omit the author or cover, the exporter reads the publisher's original EPUB package for creator names and its declared cover image. This supports titles whose metadata is missing from search, including Korean editions.
- Progress and errors go to stderr; successful absolute file paths go to stdout. Successful commands exit 0, failures exit 1, and interrupted downloads exit 130.
- `--format both` downloads chapters/assets once and validates both exports before publishing. Each file is placed atomically. If publication fails after one file is placed, the error lists exactly which file exists.
- Some books, such as Pragmatic Bookshelf titles, include blank front matter or files that only mark the end of a part. O'Reilly content wrappers containing only empty `div`, `p` and `br` elements, without inline styles or image metadata, are left out with a progress note; links to them go to the next chapter. Any other chapter without readable content stops the export.
- Missing required chapters/images/styles stop the export. Temporary staging files are removed on failures or cancellation. There is no persistent resume cache in this version.
- Temporary DNS lookup failures are retried up to three times. Persistent lookup errors identify the resource hostname; unsafe URLs and hosts resolving to non-public addresses are rejected separately.
- Authentication failures or browser-verification pages stop retrieval. Copy a fresh `orm-jwt` value; the tool does not infer that a locally decoded token authorizes access.
- If a chapter or contents link names an anchor absent from the original source HTML, the exporter warns and links to the target chapter start instead. Valid section links are preserved. Anchors lost during extraction, missing chapters and missing resources still fail validation.
- For a missing-anchor error, the diagnostic below (which takes the token only through `--jwt`) checks the source link and target chapter without exporting the whole book. It prints filenames, matching links and nearby anchor IDs; it does not print the token or chapter text. Set the chapter numbers to those in the error's `chapter-NNNN.xhtml` filenames:

  ```sh
  uv run python -m oreilly_kindle.anchor_diagnostic \
    --jwt 'YOUR_ORM_JWT_VALUE' \
    --book 0131177052 --source-chapter 22 --target-chapter 24 --anchor ch13sec1lev1
  ```

- Upstream reader endpoints are observed from the reference project, not a supported public export API. A paid subscription does not make this an official O'Reilly download feature. Consult [O'Reilly's terms](https://www.oreilly.com/terms/) and your content licence.

## Development and verification

```sh
uv sync --all-extras
uv run --all-extras python -m unittest discover -s tests -v
```

The 45 tests use offline book fixtures and cover retrieval ordering/pagination, session token validation and redirects, asset/link rewriting, EPUB structure/anchors, PDF text/bookmarks, interactive prompts, overwrite handling and staged publication. Fixture PDF pages were rendered with Poppler and visually inspected. External EPUBCheck is not bundled. See [verification details](docs/verification.md) for the review results and implementation decisions.

**A real authenticated download and on-device Kindle rendering remain unverified.** They require your explicitly supplied session and device. No credentials were read from the reference project during development.

## Credits and licence

MIT. Retrieval and export design informed by [Mosaibah/oreilly-ingest](https://github.com/Mosaibah/oreilly-ingest), itself inspired by [lorenzodifuccia/safaribooks](https://github.com/lorenzodifuccia/safaribooks). The reference project's MIT notice is retained in `LICENSE`. This is a smaller independent implementation without its web server, plugin kernel or AI export formats.
