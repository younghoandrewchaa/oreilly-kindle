# oreilly-kindle

A small terminal tool for exporting individual O'Reilly books to local EPUB or PDF for personal reading. Requires your own active subscription. O'Reilly does not officially support Kindle export; website changes can break retrieval. This tool does not remove DRM or solve browser challenges.

## Install

Python 3.11 or newer:

```sh
cd /Users/youngho/github/oreilly-kindle
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[login,pdf]'
python -m playwright install chromium
```

For EPUB only, use `python -m pip install -e .`. Browser login and PDF dependencies are optional.

## Create your cookie file

### Browser helper (recommended)

```sh
oreilly-kindle login --cookies ~/.config/oreilly-kindle/cookies.json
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
oreilly-kindle download 'https://learning.oreilly.com/library/view/working-effectively-with/0131177052/pre04.html' \
  --cookies ~/.config/oreilly-kindle/cookies.json
```

A chapter URL exports the whole book. EPUB is the default; use `--format pdf` or `--format both`. Files go into `./books`; choose a directory with `--output ~/Books`. Existing files are protected unless you pass `--overwrite`.

Implementation and verification are in progress; see the approved design and implementation plan under `docs/superpowers/`.
