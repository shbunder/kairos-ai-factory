"""Web push: what waits for the owner's answer reaches the owner's devices that turned the switch on, and no
other.

Sent, once to each device, while it is open, for a day: a question or a permission that holds a session up,
every question of an orchestrator, and a project that stands still (floor/standstill.py), once for each time
it stands still. Nothing else is sent: not what an orchestrator says otherwise, not what else Kairos itself
tells or asks. An ask answered, or a standstill over, before its push went out is not sent.

The message is a declarative one: the browser itself shows it and opens its address at a tap. A browser that
does not know those gives it to the page's script (sw.js), which does the same.

The push goes through the browser's own push service. That service sees the address it is sent to and the
words only as encrypted bytes (RFC 8291); the words are the question and where it is. The hub calls that
service, never a machine.
"""

import base64
import binascii
import json
import secrets
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from kairos import asks, crew, projects
from kairos.errors import Refused
from kairos.store import Row, Store, new_id, now

# A question is sent for this long after it was asked. A push that failed is tried again in that time only.
WINDOW = 24 * 3600
TTL = WINDOW  # seconds the push service keeps a message its device has not taken, as when the phone is off
# A push that failed is tried again at each round while the question is this new, and after that this seldom.
NEW, AGAIN = 300, 60
DECLARATIVE = 8030  # what marks a message as a declarative one
LONGEST_BODY = 500  # characters of a question in a notice: with four bytes each it still fits in one record
RECORD = 4096  # the record size of the encryption: the words, and the tag, fit in one
# Who sends it, for the push service: the public repository of Kairos, no person.
SUBJECT = 'https://github.com/shbunder/kairos-ai-factory'
LONGEST_ENDPOINT = 2048
CURVE = ec.SECP256R1()

type Sender = Callable[[str, dict[str, str], bytes], int]


def post(endpoint: str, headers: dict[str, str], body: bytes) -> int:
    """Sends one message to a device's push service. Returns the answer's status."""
    return httpx.post(endpoint, headers=headers, content=body, timeout=10).status_code


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def _unb64(text: str) -> bytes:
    """Raises Refused for what is not base64url."""
    try:
        return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
    except (binascii.Error, ValueError):
        raise Refused('That is not a key of a device.') from None


def keys(store: Store) -> Row:
    """The signing key of this hub: made once, on first use, and kept with the data."""
    row = store.one('SELECT * FROM push_key WHERE id = 1')
    if row is None:
        made = ec.generate_private_key(CURVE)
        pem = made.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode()
        public = _b64(made.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        ))  # fmt: skip
        with store.change():
            store.run('INSERT OR IGNORE INTO push_key (id, private, public) VALUES (1, ?, ?)', pem, public)
        row = store.one('SELECT * FROM push_key WHERE id = 1') or {}
    return row


def public_key(store: Store) -> str:
    """What the page subscribes with: the public half of the signing key."""
    return str(keys(store)['public'])


def subscribe(store: Store, endpoint: str, p256dh: str, auth: str) -> Row:
    """Turns the switch on for one device. A device that is given again keeps its place."""
    if not endpoint.startswith('https://') or len(endpoint) > LONGEST_ENDPOINT:
        raise Refused('A device is reached by an https address of its push service.')
    public, secret = _unb64(p256dh), _unb64(auth)
    if len(public) != 65 or public[0] != 4 or len(secret) != 16:
        raise Refused('The keys of the device are not the ones a push service gives.')
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(CURVE, public)
    except ValueError:
        raise Refused('The keys of the device are not the ones a push service gives.') from None
    with store.change():
        known = store.one('SELECT id FROM push_devices WHERE endpoint = ?', endpoint)
        if known:
            store.set('push_devices', {'id': known['id']}, p256dh=p256dh, auth=auth)
            return {'id': known['id']}
        id = new_id()
        store.add(
            'push_devices', id=id, endpoint=endpoint, p256dh=p256dh, auth=auth, made=now()
        )  # fmt: skip
    return {'id': id}


def unsubscribe(store: Store, endpoint: str) -> None:
    """Turns the switch off for one device: nothing more is sent to it."""
    with store.change():
        store.run('DELETE FROM push_devices WHERE endpoint = ?', endpoint)


def held(store: Store, endpoint: str) -> bool:
    """Whether the hub still sends to a device. The hub drops a device its push service has forgotten, and the
    page asks, so that its switch shows what the hub holds."""
    return store.one('SELECT id FROM push_devices WHERE endpoint = ?', endpoint) is not None


def encrypt(words: bytes, device: bytes, secret: bytes) -> bytes:
    """One message body in aes128gcm, as RFC 8291 says for a push service: `device` is the device's public key
    (uncompressed), `secret` its auth secret."""
    sender = ec.generate_private_key(CURVE)
    sender_public = sender.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, device))
    secret_key = _hkdf(secret, shared, b'WebPush: info\x00' + device + sender_public, 32)
    salt = secrets.token_bytes(16)
    key = _hkdf(salt, secret_key, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = _hkdf(salt, secret_key, b'Content-Encoding: nonce\x00', 12)
    sealed = AESGCM(key).encrypt(nonce, words + b'\x02', None)  # \x02: the last record's padding delimiter
    return salt + RECORD.to_bytes(4, 'big') + bytes([len(sender_public)]) + sender_public + sealed


def _hkdf(salt: bytes, key: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(key)


def _vapid(endpoint: str, private: str, public: str) -> str:
    """Says who sends it, to the push service of the device: a token signed with the hub's key."""
    parts = urlsplit(endpoint)
    token = jwt.encode(
        {'aud': f'{parts.scheme}://{parts.netloc}', 'exp': int(time.time()) + 12 * 3600, 'sub': SUBJECT},
        private,
        algorithm='ES256',
    )
    return f'vapid t={token}, k={public}'


def _waiting(store: Store, at: float) -> list[Row]:
    """The open asks the owner is told of: a question or a permission of a session that is not over, and every
    question of an orchestrator, also when its session is over, since the next one hears the answer. Not those
    of Kairos itself."""
    rows = store.all(
        'SELECT a.* FROM asks a JOIN sessions s ON s.id = a.session'
        " WHERE a.kind IN ('question', 'permission')"
        ' AND a.answered IS NULL AND a.at > ?'
        " AND (s.state NOT IN ('ended', 'failed') OR (s.role = ? AND a.kind = 'question'))"
        ' ORDER BY a.at',
        at - WINDOW,
        crew.ORCHESTRATOR,
    )
    return [one for one in rows if not asks.is_kairos(one)]


STANDSTILL = 'standstill'  # the kind of a notice that a project stands still; it is no ask


def _standing(store: Store, at: float) -> list[Row]:
    """The standstills that are told and not over, for a day, in the shape of an ask: what is sent of them."""
    rows = store.all(
        'SELECT id, project, text AS question, at FROM standstills WHERE over IS NULL AND at > ? ORDER BY at',
        at - WINDOW,
    )
    return [{**row, 'kind': STANDSTILL} for row in rows]


def _open(store: Store, ask: Row) -> bool:
    if ask['kind'] == STANDSTILL:
        return store.one('SELECT 1 FROM standstills WHERE id = ? AND over IS NULL', ask['id']) is not None
    return store.one('SELECT 1 FROM asks WHERE id = ? AND answered IS NULL', ask['id']) is not None


def _payload(store: Store, ask: Row, address: str) -> bytes:
    """What the notice says, and what a tap opens. Plain words: the project, the number of a question (a
    permission has none), and the ask itself. The name and a long ask are cut short, so that the words fit in
    one record of the encryption. A hub that was told no address of its own cannot give a whole one, which a
    declarative message needs: the script then opens the question where the page came from. A standstill
    opens the home page, which says it too."""
    name = projects.get(store, ask['project'])['name'][:60]
    titles = {'permission': f'{name}: permission', STANDSTILL: f'{name}: stands still'}
    title = titles.get(ask['kind'], f'{name}: question {ask.get("number")}')
    body = ask['question']
    where = '/' if ask['kind'] == STANDSTILL else f'/p/{ask["project"]}/board?ask={ask["id"]}'
    notice = {
        'title': title,
        'body': body if len(body) <= LONGEST_BODY else f'{body[:LONGEST_BODY]}…',
        'tag': ask['id'],
        'navigate': f'{address}{where}',
    }
    mark = {'web_push': DECLARATIVE} if address else {}
    return json.dumps({**mark, 'notification': notice}, ensure_ascii=False).encode()


def _tried(store: Store, ask: Row, device: Row, at: float) -> bool:
    """Whether a push of this ask to this device failed a moment ago, so that it is too soon to try again."""
    if at - ask['at'] < NEW:
        return False
    last = store.one('SELECT at FROM push_tried WHERE ask = ? AND device = ?', ask['id'], device['id'])
    return last is not None and at - last['at'] < AGAIN


def _send_to(store: Store, send: Sender, ask: Row, device: Row, address: str) -> bool:
    """One question to one device, if it is still open. True when the push service took it. Once it is taken,
    or the device is gone for good, it is done for that device. Any other failure is tried again later
    (see _tried)."""
    if not _open(store, ask):
        return False
    signing = keys(store)
    body = encrypt(_payload(store, ask, address), _unb64(device['p256dh']), _unb64(device['auth']))
    headers = {
        'Content-Encoding': 'aes128gcm',
        'Content-Type': 'application/octet-stream',
        'TTL': str(TTL),
        'Urgency': 'high',
        'Authorization': _vapid(device['endpoint'], str(signing['private']), str(signing['public'])),
    }
    try:
        status = send(device['endpoint'], headers, body)
    except httpx.HTTPError:
        return False
    if status in (404, 410):  # the device took the switch off, or its push service forgot it
        with store.change():
            store.run('DELETE FROM push_devices WHERE id = ?', device['id'])
        return False
    if not 200 <= status < 300:
        return False
    with store.change():
        store.run(
            'INSERT OR IGNORE INTO push_sent (ask, device, at) VALUES (?, ?, ?)',
            ask['id'],
            device['id'],
            now(),
        )
        store.run('DELETE FROM push_tried WHERE ask = ? AND device = ?', ask['id'], device['id'])
    return True


def send_due(store: Store, send: Sender = post, at: float = 0.0, address: str = '') -> int:
    """Sends each ask that waits for the owner, and each standstill, to each device with the switch on, once.
    Returns how many were sent. `at`: the moment to judge by; 0 is now. `address`: where the page is, as the
    hub was told."""
    at = at or now()
    sent = 0
    for ask in [*_waiting(store, at), *_standing(store, at)]:
        devices = store.all(
            'SELECT * FROM push_devices WHERE id NOT IN (SELECT device FROM push_sent WHERE ask = ?)',
            ask['id'],
        )
        for device in devices:
            if _tried(store, ask, device, at):
                continue
            with store.change():
                store.put('push_tried', ('ask', 'device'), ask=ask['id'], device=device['id'], at=at)
            sent += _send_to(store, send, ask, device, address)
    return sent
