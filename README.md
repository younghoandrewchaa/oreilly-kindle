# oreilly-kindle

A small terminal tool for exporting individual O'Reilly books to local EPUB or PDF for personal reading. Requires your own active subscription. O'Reilly does not officially support Kindle export; website changes can break retrieval. This tool does not remove DRM or solve browser challenges.

This project is independent and is not affiliated with, endorsed by, or sponsored by O'Reilly Media or Amazon. O'Reilly and Kindle are trademarks of their respective owners.

**O'Reilly's published [Membership Agreement](https://www.oreilly.com/membership-agreement/) prohibits automated retrieval outside the Service's own search and retrieval features, including automated downloads. This tool's download functionality conflicts with that restriction; a paid subscription does not override it.** The MIT licence covers this software, not O'Reilly's content or permission to access the Service. Obtain appropriate permission before using the downloader, and do not redistribute downloaded content. These statements do not establish legal permission to use or distribute the tool.

## Install

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and use Python 3.11 or newer. Run these commands from the project directory:

```sh
cd oreilly-kindle
uv sync --extra login --extra pdf
uv run --extra login --extra pdf playwright install chromium
```

`uv` creates and manages `.venv`; shell activation is unnecessary.

The `--extra` flags enable optional dependency sets declared in `pyproject.toml`. Plain `uv sync` installs the core EPUB exporter. `login` adds Playwright for the browser cookie helper; `pdf` adds WeasyPrint and pypdf for PDF export. Choose the features you need:

| Features | Install command |
| --- | --- |
| EPUB with a manually created cookie file | `uv sync` |
| EPUB with the browser cookie helper | `uv sync --extra login` |
| EPUB and PDF with a manually created cookie file | `uv sync --extra pdf` |
| EPUB, PDF and the browser cookie helper | `uv sync --extra login --extra pdf` |

The examples below select both extras. If you chose a smaller setup, use the same selection with `uv run`: for example, `uv run oreilly-kindle download …` for core EPUB, or `uv run --extra login oreilly-kindle login …` for the browser helper. Install Chromium only when using the helper. See [uv's optional dependency documentation](https://docs.astral.sh/uv/concepts/projects/sync/#syncing-optional-dependencies).

The repository includes `uv.lock` to keep dependency versions consistent. Use `uv sync --locked --extra login --extra pdf` to install without updating the lockfile. Use `uv lock --upgrade` when you intentionally want dependency updates, then review and commit the changed lockfile.

## Create your cookie file

### Browser helper (recommended)

```sh
uv run --extra login --extra pdf oreilly-kindle login --cookies ~/.config/oreilly-kindle/cookies.json
```

A fresh visible browser opens. Sign in to O'Reilly yourself, including any SSO steps. Return to the terminal and type `save` to export that session. The browser then closes. The helper does not open your existing browser profiles or collect passwords. It saves only cookies applicable to O'Reilly Learning, with owner-only permissions. Press Enter to cancel. To refresh an existing file, add `--overwrite`.

If sign-in is blocked in the helper browser, use the manual steps below. The helper does not automate challenges.

### Manual method

1. Sign in to `https://learning.oreilly.com/` in your usual browser and open a book.
2. Open Developer Tools. In Chrome/Edge use **Application → Storage → Cookies → https://learning.oreilly.com**. In Firefox use **Storage → Cookies**.
3. Copy the applicable cookie **names and values** into a JSON object. Include `orm-jwt` and applicable browser-management cookies such as `_abck` and `bm_*` if present. JavaScript's `document.cookie` omits HttpOnly cookies, so use the developer-tools cookie table.
4. Create a private file, for example:

```sh
mkdir -p ~/.config/oreilly-kindle
umask 077
${EDITOR:-vi} ~/.config/oreilly-kindle/cookies.json
chmod 600 ~/.config/oreilly-kindle/cookies.json
```

Use this structure, replacing placeholders with your own values:

```json
{
  "orm-jwt": "YOUR_SESSION_VALUE",
  "_abck": "YOUR_COOKIE_VALUE"
}
```

Do not add placeholder cookies that are absent from your session. Use valid JSON: quoted names/values, no comments or trailing commas. A name/value cookie file from `oreilly-ingest` is also accepted when passed explicitly.

**Cookies grant access to your account.** Keep the file private; do not paste it into chat, commit it, or share it. Session tokens expire; repeat login or manual export if retrieval rejects the session. This repository ignores `cookies*.json`, but keep credentials outside the repository regardless.

## Download

```sh
uv run --extra login --extra pdf oreilly-kindle download 'https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html' \
  --cookies ~/.config/oreilly-kindle/cookies.json
```

A chapter URL exports the whole book. EPUB is the default; use `--format pdf` or `--format both`. Files go into `./books`; choose a directory with `--output ~/Books`. Existing files are protected unless you pass `--overwrite`.

The approved design and implementation plan are under `docs/superpowers/`.

### PDF support

PDF rendering uses WeasyPrint and native Pango libraries. On macOS, install the native libraries with Homebrew (`brew install pango`) if they are missing. If Python cannot find the libraries on Apple Silicon, start your shell with:

```sh
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}
```

On Intel Macs the Homebrew library directory is usually `/usr/local/lib`. See [WeasyPrint installation and troubleshooting](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) for your operating system. EPUB exports do not import or require the PDF renderer.

PDF pages use 157 × 210 mm dimensions, 12 mm margins, 11 pt body text and 8.5 pt code, with searchable text, page numbers, bookmarks and a clickable contents page. This is a reading layout, not a reproduction of the publisher's pagination. Very wide tables/code may still need zoom. EPUB preserves publisher styles and reflows with the reader's font settings.

## Read on Kindle Scribe

Open [Amazon Send to Kindle](https://www.amazon.co.uk/sendtokindle) yourself and upload the generated EPUB or PDF. EPUB is converted for Kindle reading; copying a raw EPUB over USB is not the intended workflow. For PDF annotation, use Send to Kindle and preserve the original/fixed layout when that option is available. Annotation support varies with device and firmware.

Amazon documents [supported document types](https://digprjsurvey.amazon.co.uk/csad/help/node/G5WYD9SAF7PGXRNA) and [Scribe note support](https://digprjsurvey.amazon.co.uk/csad/help/node/TNtSm13k3txFI4EvDV). This tool only creates local files and never accesses your Amazon account.

## Behaviour and troubleshooting

- Progress and errors go to stderr; successful absolute file paths go to stdout. Successful commands exit 0, failures exit 1, and interrupted downloads exit 130.
- `--format both` downloads chapters/assets once and validates both exports before publishing. Each file is placed atomically. If publication fails after one file is placed, the error lists exactly which file exists.
- Missing required chapters/images/styles stop the export. Temporary staging files are removed on failures or cancellation. There is no persistent resume cache in this version.
- Authentication failures or browser-verification pages stop retrieval. Refresh your cookie file; the tool does not infer that a locally decoded token authorizes access.
- If the login helper says Chromium is missing, run `uv run --extra login --extra pdf playwright install chromium` from the project directory. If browser sign-in is rejected, use manual cookie setup instead.
- If a chapter or contents link names an anchor absent from the original source HTML, the exporter warns and links to the target chapter start instead. Valid section links are preserved. Anchors lost during extraction, missing chapters and missing resources still fail validation.
- For a missing-anchor error, the diagnostic below checks the source link and target chapter without exporting the whole book. It prints filenames, matching links and nearby anchor IDs; it does not print cookies or chapter text. Set the chapter numbers to those in the error's `chapter-NNNN.xhtml` filenames:

  ```sh
  uv run --extra login --extra pdf python -m oreilly_kindle.anchor_diagnostic \
    --cookies ~/.config/oreilly-kindle/cookies.json \
    --book 0131177052 --source-chapter 22 --target-chapter 24 --anchor ch13sec1lev1
  ```

- Upstream reader endpoints are observed from the reference project, not a supported public export API. A paid subscription does not make this an official O'Reilly download feature. Consult [O'Reilly's terms](https://www.oreilly.com/terms/) and your content licence.

## Development and verification

```sh
uv sync --all-extras
uv run --all-extras python -m unittest discover -s tests -v
```

The 42 tests use offline book fixtures and cover retrieval ordering/pagination, scoped cookies and redirects, asset/link rewriting, EPUB structure/anchors, PDF text/bookmarks, login cancellation, overwrite handling and staged publication. Fixture PDF pages were rendered with Poppler and visually inspected. External EPUBCheck is not bundled. See [verification details](docs/verification.md) for the review results and implementation decisions.

**A real authenticated download and on-device Kindle rendering remain unverified.** They require your explicitly supplied session and device. No credentials were read from the reference project during development.

## Credits and licence

MIT. Retrieval and export design informed by [Mosaibah/oreilly-ingest](https://github.com/Mosaibah/oreilly-ingest), itself inspired by [lorenzodifuccia/safaribooks](https://github.com/lorenzodifuccia/safaribooks). The reference project's MIT notice is retained in `LICENSE`. This is a smaller independent implementation without its web server, plugin kernel or AI export formats.
