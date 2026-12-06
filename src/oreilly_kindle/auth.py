"""Session cookie built from an explicitly supplied orm-jwt value."""
import base64
import json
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
    token = cookies.get('orm-jwt', '')
    try:
        payload = token.split('.')[1]
        expiry = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))['exp']
    except (IndexError, ValueError, KeyError, TypeError):
        return  # Not a decodable JWT; let the server decide.
    if isinstance(expiry, (int, float)) and expiry <= time.time():
        raise Error('Your O\'Reilly session has expired; chapters would download as truncated previews. '
                    'Copy a fresh orm-jwt value from your browser and try again.')
