"""The door: how a request proves who sends it.

A program sends its key in `Authorization: Bearer`. The owner's browser holds a cookie, given for the
owner's key or for a Cloudflare Access sign-in with the owner's address. A browser's changes must also
carry the header X-Kairos, which no other site can make it send.
"""

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

import jwt
from fastapi import Request

from kairos.errors import Refused
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, Who, key_id, still_good, who_has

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
        self._access_keys: dict[str, Any] = {}
        self._fetched = 0.0
        self._fetching = threading.Lock()

    def cookie(self, key: str) -> str:
        """Good for a while, and only as long as the key it was given for."""
        told = f'{int(time.time()) + STAYS}.{key}'
        return f'{told}.{self._sign(told)}'

    def _sign(self, text: str) -> str:
        return hmac.new(self._secret, text.encode(), hashlib.sha256).hexdigest()

    def _good_cookie(self, value: str) -> bool:
        told, _, sign = value.rpartition('.')
        until, _, key = told.partition('.')
        signed = hmac.compare_digest(sign.encode(), self._sign(told).encode())
        return signed and int(until) > time.time() and still_good(self.store, key)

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
        return self.cookie(key_id(self.store, key.strip()))

    def _access_key(self, team: str, name: str) -> Any:
        """Cloudflare's key with that name. A made-up name does not keep the hub fetching."""
        with self._fetching:
            if name not in self._access_keys and time.time() - self._fetched > 60:
                self._fetched = time.time()
                known = jwt.PyJWKClient(f'{team}/cdn-cgi/access/certs', timeout=5).get_signing_keys()
                self._access_keys = {str(one.key_id): one.key for one in known}
            if name not in self._access_keys:
                raise jwt.InvalidKeyError(name)
            return self._access_keys[name]

    def _through_access(self, token: str) -> bool:
        team = f'https://{self.settings.access_team}.cloudflareaccess.com'
        try:
            key = self._access_key(team, str(jwt.get_unverified_header(token).get('kid')))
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
