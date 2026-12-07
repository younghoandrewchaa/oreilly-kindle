"""Session cookie built from an explicitly supplied orm-jwt value."""
import base64
import json
import math
import os
from pathlib import Path
import tempfile
import time

from .errors import Error


def session_cookies(jwt: str) -> dict[str, str]:
    jwt = jwt.strip()
    if not jwt:
        raise Error('Supply the orm-jwt cookie value with --jwt.')
    if any(ord(c) < 32 or ord(c) == 127 or c in ';,' or c.isspace() for c in jwt):
        raise Error('The --jwt value contains characters a cookie value cannot hold.')
    return {'orm-jwt': jwt}


def check_session(cookies: dict[str, str]) -> None:
    """Refuse an expired orm-jwt: O'Reilly then serves truncated previews with HTTP 200."""
    expiry = token_expiry(cookies.get('orm-jwt', ''))
    if expiry is not None and expiry <= time.time():
        raise Error('Your O\'Reilly session has expired; chapters would download as truncated previews. '
                    'Copy a fresh orm-jwt value from your browser and try again.')


def token_expiry(token: str) -> float | None:
    try:
        payload = token.split('.')[1]
        expiry = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp']
        if type(expiry) in (int, float) and math.isfinite(expiry):
            return expiry
    except (IndexError, ValueError, KeyError, TypeError, OverflowError):
        pass
    return None


def session_path() -> Path:
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'oreilly-kindle/session.json'


def load_session() -> str | None:
    """Reuse only well-formed cookies with a known future expiry; the server still validates them."""
    try:
        token = json.loads(session_path().read_text(encoding='utf-8'))['jwt']
        if not isinstance(token, str):
            return None
        token = session_cookies(token)['orm-jwt']
        expiry = token_expiry(token)
        return token if expiry is not None and expiry > time.time() else None
    except (OSError, ValueError, KeyError, TypeError, Error):
        return None


def save_session(token: str) -> None:
    token = session_cookies(token)['orm-jwt']
    expiry = token_expiry(token)
    if expiry is None or expiry <= time.time():
        return
    path = session_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # mkstemp creates a private file even when the user's umask is permissive.
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.session-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'jwt': token}, stream)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
