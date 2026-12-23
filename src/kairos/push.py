"""Web push: a question or a permission that blocks work reaches the owner's devices that turned the switch
on, and no other.

A session that asked the owner a question or a permission stops until it is answered, so that ask is sent,
once to each device, while it is still open and new. Nothing else is sent: not a question of the orchestrator,
not one Kairos asks itself. An ask answered before its push went out is not sent.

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
WINDOW = 300.0
TTL = 300  # seconds the push service keeps a message its device has not taken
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
    """The asks that block work and are still open: a worker's session asked them (a question or a
    permission), and it is not over. Those of the orchestrator and of Kairos itself are no such ask."""
    rows = store.all(
        'SELECT a.* FROM asks a JOIN sessions s ON s.id = a.session'
        " WHERE a.kind IN ('question', 'permission')"
        " AND a.answered IS NULL AND a.at > ? AND s.role != ? AND s.state NOT IN ('ended', 'failed')"
        ' ORDER BY a.at',
        at - WINDOW,
        crew.ORCHESTRATOR,
    )
    return [one for one in rows if not asks.is_kairos(one)]


def _open(store: Store, id: str) -> bool:
    return store.one('SELECT 1 FROM asks WHERE id = ? AND answered IS NULL', id) is not None


def _payload(store: Store, ask: Row) -> bytes:
    """What the notice says. Plain words: the project, the number of a question (a permission has none), and
    the ask itself. The name is cut short, so that the words fit in one record of the encryption."""
    name = projects.get(store, ask['project'])['name'][:60]
    title = f'{name}: permission' if ask['kind'] == 'permission' else f'{name}: question {ask["number"]}'
    return json.dumps(
        {
            'title': title,
            'body': ask['question'],
            'tag': ask['id'],
            'url': f'/p/{ask["project"]}',
        },
        ensure_ascii=False,
    ).encode()


def _send_to(store: Store, send: Sender, ask: Row, device: Row) -> bool:
    """One question to one device, if it is still open. True when the push service took it. Once it is taken,
    or the device is gone for good, it is done for that device. Any other failure is tried again at the next
    round, while the question is new."""
    if not _open(store, ask['id']):
        return False
    signing = keys(store)
    body = encrypt(_payload(store, ask), _unb64(device['p256dh']), _unb64(device['auth']))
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
    return True


def send_due(store: Store, send: Sender = post, at: float = 0.0) -> int:
    """Sends each ask that blocks work to each device with the switch on, once. Returns how many were
    sent. `at`: the moment to judge by; 0 is now."""
    at = at or now()
    sent = 0
    for ask in _waiting(store, at):
        devices = store.all(
            'SELECT * FROM push_devices WHERE id NOT IN (SELECT device FROM push_sent WHERE ask = ?)',
            ask['id'],
        )
        sent += sum(_send_to(store, send, ask, device) for device in devices)
    return sent
