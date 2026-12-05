"""Explicit session import; no existing browser profile access."""
import base64
import json
import os
from pathlib import Path
import re
import tempfile
import time

from .errors import Error


def load_cookies(path: Path) -> dict[str, str]:
    try:
        cookies = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise Error('Cannot read cookie JSON. Create it using the README instructions or login command.') from None
    if not isinstance(cookies, dict) or not cookies:
        raise Error('Cookie file must contain a nonempty JSON object of cookie names and string values.')
    for name, value in cookies.items():
        if not isinstance(name, str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
            raise Error('Cookie file contains an invalid cookie name.')
        if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 or c == ';' for c in value):
            raise Error('Cookie file contains an invalid cookie value.')
    return cookies


def check_session(cookies: dict[str, str]) -> None:
    """Refuse an expired orm-jwt: O'Reilly then serves truncated previews with HTTP 200."""
    token = cookies.get('orm-jwt', '')
    try:
        payload = token.split('.')[1]
        expiry = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp']
    except (IndexError, ValueError, KeyError, TypeError):
        return  # Not a decodable JWT; let the server decide.
    if isinstance(expiry, (int, float)) and expiry <= time.time():
        raise Error('Your O\'Reilly session has expired; chapters would download as truncated previews. '
                    'Refresh the cookie file with the login command (add --overwrite) and try again.')


def save_cookies(path: Path, cookies: dict[str, str], *, overwrite: bool = False) -> None:
    path = path.expanduser().absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.cookie-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(cookies, stream)
            stream.write('\n')
        if overwrite:
            os.replace(temp, path)
        else:
            try:
                os.link(temp, path)
            except FileExistsError:
                raise Error('Cookie file already exists; pass --overwrite to replace it.') from None
    finally:
        Path(temp).unlink(missing_ok=True)


def select_cookies(cookies: list[dict]) -> dict[str, str]:
    selected: dict[str, str] = {}
    for cookie in cookies:
        domain = cookie.get('domain', '').lstrip('.').lower()
        if domain not in {'oreilly.com', 'learning.oreilly.com'}:
            continue
        expires = cookie.get('expires', -1)
        if expires > 0 and expires <= time.time():
            continue
        name, value = cookie['name'], cookie['value']
        if name in selected and selected[name] != value:
            raise Error('Ambiguous cookie scopes; use the manual cookie-file instructions.')
        selected[name] = value
    if not selected:
        raise Error('No O’Reilly cookies found. Complete sign-in before exporting.')
    return selected


def browser_driver():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Error('Login helper requires: uv sync --extra login; uv run --extra login playwright install chromium') from None
    return sync_playwright()


def login(path: Path, *, overwrite: bool = False) -> None:
    path = path.expanduser()
    if path.exists() and not overwrite:
        raise Error('Cookie file already exists; pass --overwrite to replace it.')
    try:
        with browser_driver() as driver:
            browser = driver.chromium.launch(headless=False)
            try:
                context = browser.new_context()
                try:
                    page = context.new_page()
                    page.goto('https://learning.oreilly.com/', wait_until='domcontentloaded')
                    answer = input('Sign in to O’Reilly in the browser. Type save here to export the session, or Enter to cancel: ')
                    if answer.strip().lower() != 'save':
                        raise Error('Login cancelled; no cookie file written.')
                    cookies = select_cookies(context.cookies('https://learning.oreilly.com/'))
                    if 'orm-jwt' not in cookies:
                        raise Error('No signed-in session token found. Finish sign-in or use manual cookie setup.')
                    save_cookies(path, cookies, overwrite=overwrite)
                finally:
                    context.close()
            finally:
                browser.close()
    except (EOFError, KeyboardInterrupt):
        raise Error('Login cancelled; no cookie file written.') from None
    except Error:
        raise
    except Exception:
        raise Error('Browser login failed. Install the helper browser, or use manual cookie setup in README.') from None
