"""The door: how a request proves who sends it.

A program sends its key in `Authorization: Bearer`. The owner's browser holds a cookie, given for the
owner's key or for a Cloudflare Access sign-in with the owner's address. A browser's changes must also
carry the header X-Kairos, which no other site can make it send.
"""

import hashlib
import hmac
import secrets
import time
from typing import Any

import jwt
from fastapi import Request

from kairos.errors import Refused
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, Who, who_has

COOKIE = 'kairos'
STAYS = 30 * 86400
SAFE = ('GET', 'HEAD', 'OPTIONS')


class Door:
    def __init__(self, store: Store, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        secret = store.folder / 'cookie.secret'
        if not secret.exists():
            secret.touch(mode=0o600)
            secret.write_text(secrets.token_hex(32))
        self._secret = secret.read_text().encode()
        self._wrong: list[float] = []
        self._access_keys: Any = None

    def cookie(self) -> str:
        until = str(int(time.time()) + STAYS)
        return f'{until}.{self._sign(until)}'

    def _sign(self, text: str) -> str:
        return hmac.new(self._secret, text.encode(), hashlib.sha256).hexdigest()

    def _good_cookie(self, value: str) -> bool:
        until, _, sign = value.partition('.')
        return until.isdigit() and hmac.compare_digest(sign, self._sign(until)) and int(until) > time.time()

    def sign_in(self, key: str) -> str:
        """A cookie for the owner's key. After ten wrong keys in a minute, nobody gets in for a while."""
        now = time.time()
        self._wrong = [at for at in self._wrong if at > now - 60]
        if len(self._wrong) >= 10:
            raise Refused('Too many wrong keys. Try again in a minute.', 429)
        who = who_has(self.store, key.strip())
        if who is None or not who.owner:
            self._wrong.append(now)
            raise Refused("That is not the owner's key.", 401)
        return self.cookie()

    def _through_access(self, token: str) -> bool:
        team = f'https://{self.settings.access_team}.cloudflareaccess.com'
        if self._access_keys is None:
            self._access_keys = jwt.PyJWKClient(f'{team}/cdn-cgi/access/certs', cache_keys=True)
        try:
            key = self._access_keys.get_signing_key_from_jwt(token).key
            told = jwt.decode(
                token, key, algorithms=['RS256'], audience=self.settings.access_audience, issuer=team
            )
        except jwt.PyJWTError:
            return False
        return str(told.get('email', '')).lower() == self.settings.owner_email

    def who(self, request: Request) -> Who:
        scheme, _, key = request.headers.get('authorization', '').partition(' ')
        if scheme.lower() == 'bearer' and key:
            found = who_has(self.store, key.strip())
            if found is None or found.kind == 'upload':
                raise Refused('That key is not known here, or not any more.', 401)
            return found
        if not self._browser(request):
            raise Refused('Sign in first.', 401)
        if request.method not in SAFE and request.headers.get('x-kairos') != '1':
            raise Refused('That request did not come from Kairos.', 403)
        return OWNER

    def _browser(self, request: Request) -> bool:
        if self._good_cookie(request.cookies.get(COOKIE, '')):
            return True
        token = request.headers.get('cf-access-jwt-assertion', '')
        return bool(self.settings.access and token and self._through_access(token))
