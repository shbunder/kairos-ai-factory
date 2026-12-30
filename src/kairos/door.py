"""The door: how a request proves who sends it.

A program sends its key in `Authorization: Bearer`. The owner's browser holds a cookie, given for the
owner's key. Behind Cloudflare Access every request says who signed in there: the owner's address is the
owner, an address the owner invited is that person, and any other is nobody. A browser's changes must also
carry the header X-Kairos, which no other site can make it send.

Nobody gets in unless it is sure who they are. 401: they may not come in, and an open page closes. 503: this
cannot be checked just now, so they get nothing, but the page stays open and asks again.
"""

import hashlib
import hmac
import http.client
import secrets
import threading
import time
from dataclasses import replace
from typing import Any

import jwt
from fastapi import Request

from kairos.errors import Refused
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, Who, key_id, one_spelling, signed_in, still_good, who_has

COOKIE = 'kairos'
STAYS = 30 * 86400
CANNOT_CHECK = (
    'Kairos cannot check who you are just now: it does not reach Cloudflare. It tries again by itself.'
)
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
        self._came = True  # what it fetched last
        self._fetching = threading.Lock()

    def cookie(self, key: str) -> str:
        """Good for a while, and only as long as the key it was given for."""
        told = f'{int(time.time()) + STAYS}.{key}'
        return f'{told}.{self._sign(told)}'

    def _sign(self, text: str) -> str:
        return hmac.new(self._secret, text.encode(), hashlib.sha256).hexdigest()

    def _key_of(self, value: str) -> str:
        """The id of the key a cookie was given for; nothing when either is not good any more."""
        told, _, sign = value.rpartition('.')
        until, _, key = told.partition('.')
        signed = hmac.compare_digest(sign.encode(), self._sign(told).encode())
        return key if signed and int(until) > time.time() and still_good(self.store, key) else ''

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
                self._fetched, self._came = time.time(), False
                try:
                    known = jwt.PyJWKClient(f'{team}/cdn-cgi/access/certs', timeout=5).get_signing_keys()
                except (jwt.PyJWTError, http.client.HTTPException, OSError, ValueError) as problem:
                    raise Refused(CANNOT_CHECK, 503) from problem
                self._access_keys, self._came = {str(one.key_id): one.key for one in known}, True
            if name not in self._access_keys:
                if not self._came:
                    raise Refused(CANNOT_CHECK, 503)
                raise jwt.InvalidKeyError(name)
            return self._access_keys[name]

    def _through_access(self, token: str) -> str:
        """The address that signed in there; nothing when Cloudflare did not say this. Refuses when that
        cannot be checked."""
        team = f'https://{self.settings.access_team}.cloudflareaccess.com'
        try:
            key = self._access_key(team, str(jwt.get_unverified_header(token).get('kid')))
            told = jwt.decode(
                token, key, algorithms=['RS256'], audience=self.settings.access_audience, issuer=team,
                options={'require': ['exp']},
            )  # fmt: skip
        except jwt.PyJWTError:
            return ''
        end = told.get('exp')
        if isinstance(end, bool) or not isinstance(end, int | float):
            return ''  # an end that is not a number: nobody can say when this sign-in stops
        return one_spelling(str(told.get('email') or ''))

    def who(self, request: Request) -> Who:
        scheme, _, key = request.headers.get('authorization', '').partition(' ')
        if scheme.lower() == 'bearer' and key:
            found = who_has(self.store, key.strip())
            if found is None or found.kind == 'upload':
                raise Refused('That key is not known here, or not any more.', 401)
            return found
        who = self._browser(request)
        if request.method not in SAFE and request.headers.get('x-kairos') != '1':
            raise Refused('That request did not come from Kairos.', 403)
        return who

    def program(self, request: Request) -> Who:
        """For what programs use. Somebody who was invited has no key for those yet."""
        who = self.who(request)
        if who.invited:
            raise Refused('This is for programs, with a key of their own.', 403)
        return who

    def _browser(self, request: Request) -> Who:
        if key := self._key_of(request.cookies.get(COOKIE, '')):
            return replace(OWNER, key=key)
        token = request.headers.get('cf-access-jwt-assertion', '')
        address = self._through_access(token) if self.settings.access and token else ''
        if not address:
            raise Refused('Sign in first.', 401)
        if address == self.settings.owner_email:
            return OWNER
        who = signed_in(self.store, address)
        if who is None:
            raise Refused(f'{address} was not invited here. The owner can do that.', 401)
        return who
