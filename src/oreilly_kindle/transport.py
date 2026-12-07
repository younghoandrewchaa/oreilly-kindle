"""Bounded HTTPS retrieval with explicit per-request credential scoping."""
import ipaddress
import json
import socket
import time
from urllib.parse import urljoin, urlsplit

from .errors import Error


def validate_url(url: str) -> list[str]:
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError
    except ValueError:
        raise Error('Resource URL is unsafe; expected HTTPS without credentials on port 443.') from None
    for attempt in range(3):
        try:
            addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
            break
        except socket.gaierror as error:
            if error.errno == socket.EAI_AGAIN and attempt < 2:
                time.sleep(attempt + 1)
                continue
            raise Error(f'Resource host {parsed.hostname!r} could not be resolved (DNS lookup failed).') from None
        except OSError:
            raise Error(f'Resource host {parsed.hostname!r} could not be resolved (DNS lookup failed).') from None
    if not addresses:
        raise Error(f'Resource host {parsed.hostname!r} has no DNS addresses.')
    if any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise Error(f'Resource host {parsed.hostname!r} resolves to a non-public address; export stopped.')
    return list(dict.fromkeys(row[4][0] for row in addresses))


def create_session():
    try:
        from curl_cffi import requests
    except ImportError:
        raise Error('Install the package dependencies first: uv sync') from None
    return requests.Session(impersonate='safari17_0', trust_env=False)


class Client:
    def __init__(self, cookies: dict[str, str]):
        self.cookies = cookies
        self.session = create_session()
        self.last_request = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.session.close()

    def get_bytes(self, url: str) -> bytes:
        current = urljoin('https://learning.oreilly.com/', url)
        for redirect in range(6):
            addresses = validate_url(current)
            host = urlsplit(current).hostname
            from curl_cffi.const import CurlOpt
            pinned = ','.join('[' + address + ']' if ':' in address else address for address in addresses)
            self.session.curl_options = {CurlOpt.PROXY: b'', CurlOpt.RESOLVE: [f'{host}:443:{pinned}'.encode()]}
            headers = {'Accept': '*/*'}
            if host == 'learning.oreilly.com':
                headers['Cookie'] = '; '.join(f'{key}={value}' for key, value in self.cookies.items())
            response = None
            for attempt in range(3):
                time.sleep(max(0, 0.5 - (time.monotonic() - self.last_request)))
                self.last_request = time.monotonic()
                try:
                    # Clear server-set cookies so they cannot bleed across asset hosts.
                    if hasattr(self.session, 'cookies'):
                        self.session.cookies.clear()
                    response = self.session.get(current, headers=headers, timeout=30, allow_redirects=False)
                except Exception:
                    if attempt == 2:
                        raise Error('Network request failed after three attempts.') from None
                    time.sleep(attempt + 1)
                    continue
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    if attempt < 2:
                        time.sleep(attempt + 1)
                        continue
                break
            if response is None:
                raise Error('No response received.')
            status = response.status_code
            if status in {301, 302, 303, 307, 308}:
                location = response.headers.get('Location', response.headers.get('location'))
                if not location:
                    raise Error('Resource redirect is missing its destination.')
                current = urljoin(current, location)
                if any(part in urlsplit(current).path.lower() for part in ['/login', '/signin']):
                    raise Error('Session rejected; copy a fresh orm-jwt value and pass it with --jwt.')
                continue
            if status in {401, 403}:
                raise Error('Session rejected or browser verification required; copy a fresh orm-jwt value from a normal browser.')
            if status != 200:
                raise Error(f'Resource retrieval failed (HTTP {status}).')
            # Callers decide whether an empty body is acceptable (an empty stylesheet is valid).
            body = response.content
            prefix = body[:5000].lower()
            if any(marker in prefix for marker in [b'<title>captcha', b'id="captcha"', b'<title>access denied', b'<title>just a moment', b'name="password"']):
                raise Error('Browser sign-in or verification required; export stopped.')
            return body
        raise Error('Too many resource redirects.')

    def get_json(self, url: str) -> dict | list:
        try:
            value = json.loads(self.get_bytes(url))
        except (ValueError, UnicodeError):
            raise Error('Expected book metadata but received a different response. Refresh the session.') from None
        if not isinstance(value, (dict, list)):
            raise Error('Unexpected book metadata response.')
        return value
