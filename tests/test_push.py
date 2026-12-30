"""The notices of web push: a question or a permission that holds a session up, and every question of an
orchestrator, is sent, once, to each device that turned the switch on, while it is open, for a day. Nothing
else is sent. A tap opens that question. The message is what RFC 8291 says, and the push service's key checks
out. The routes are the owner's: nobody else turns a switch on."""

import base64
import json
import secrets
import subprocess
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from conftest import Hub, until
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient

from kairos import asks, push, tickets, tickets_write
from kairos.errors import Refused
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store, now
from kairos.who import KAIROS, Who

ENDPOINT = 'https://push.example.com/send/one'
ADDRESS = 'https://factory.example.com'
CURVE = ec.SECP256R1()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


class Device:
    """A browser's end of a subscription: its key pair and its auth secret, as the page makes them."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(CURVE)
        self.public = self.key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.secret = secrets.token_bytes(16)

    def told(self, endpoint: str = ENDPOINT) -> dict[str, Any]:
        return {'endpoint': endpoint, 'keys': {'p256dh': b64(self.public), 'auth': b64(self.secret)}}

    def read(self, body: bytes) -> dict[str, Any]:
        """RFC 8291 from the device's side: the message is opened with its key and its secret."""
        salt, idlen = body[:16], body[20]
        sender = body[21 : 21 + idlen]
        sealed = body[21 + idlen :]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, sender))
        info = b'WebPush: info\x00' + self.public + sender
        ikm = HKDF(hashes.SHA256(), 32, self.secret, info).derive(shared)
        key = HKDF(hashes.SHA256(), 16, salt, b'Content-Encoding: aes128gcm\x00').derive(ikm)
        nonce = HKDF(hashes.SHA256(), 12, salt, b'Content-Encoding: nonce\x00').derive(ikm)
        plain = AESGCM(key).decrypt(nonce, sealed, None)
        assert plain.endswith(b'\x02')  # the last record's delimiter, and nothing after it
        return json.loads(plain[:-1])


class Pipe:
    """The push service: each message is taken with the next answer, and 201 when none is left."""

    def __init__(self, *answers: int) -> None:
        self.answers = list(answers)
        self.sent: list[tuple[str, dict[str, str], bytes]] = []

    def __call__(self, endpoint: str, headers: dict[str, str], body: bytes) -> int:
        self.sent.append((endpoint, headers, body))
        return self.answers.pop(0) if self.answers else 201


def session(store: Store, id: str, role: str = 'builder', state: str = 'working') -> None:
    store.add(
        'sessions',
        id=id,
        project='thing',
        machine='box',
        role=role,
        state=state,
        started=now(),
        updated=now(),
    )


def worker_asks(store: Store, id: str = 's1', question: str = 'Which one?') -> str:
    return asks.add(store, Who('agent', id, 'thing', id), 'thing', question, session=id)['id']


def subscribe(store: Store, device: Device | None = None) -> Device:
    device = device or Device()
    push.subscribe(store, ENDPOINT, b64(device.public), b64(device.secret))
    return device


def test_a_question_that_holds_a_worker_up_is_sent_once_to_each_device(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    pipe = Pipe()
    assert push.send_due(store, pipe) == 1
    assert [endpoint for endpoint, _, _ in pipe.sent] == [ENDPOINT]
    assert push.send_due(store, pipe) == 0  # the same question is not sent again
    assert len(pipe.sent) == 1


def test_a_permission_that_holds_a_worker_up_is_sent_once(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    asks.add(
        store, Who('agent', 's1', 'thing', 's1'), 'thing', 'May it run tests?', '', ['Allow', 'Deny'],
        kind='permission', session='s1',
    )  # fmt: skip
    pipe = Pipe()
    assert push.send_due(store, pipe) == 1
    assert push.send_due(store, pipe) == 0
    assert len(pipe.sent) == 1


@pytest.mark.parametrize('state', ['working', 'ended'])
def test_a_question_of_an_orchestrator_is_sent_once(store: Store, project: str, state: str) -> None:
    """Also when its session is over: the next one hears the answer."""
    device = subscribe(store)
    session(store, 'lead', role='orchestrator', state=state)
    worker_asks(store, 'lead', 'Which first?')
    pipe = Pipe()
    assert push.send_due(store, pipe) == 1
    assert push.send_due(store, pipe) == 0
    assert [device.read(body)['notification']['body'] for _, _, body in pipe.sent] == ['Which first?']


def test_what_an_orchestrator_says_otherwise_is_not_sent(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 'lead', role='orchestrator')
    lead = Who('agent', 'lead', 'thing', 'lead')
    key = tickets_write.add(store, lead, 'thing', 'A thing')['key']
    tickets.note(store, 'thing', key, 'comment', 'Does this wait for you?', lead)
    store.set('sessions', {'id': 'lead'}, said='Shall I go on?')
    pipe = Pipe()
    assert push.send_due(store, pipe) == 0
    assert pipe.sent == []


def test_news_of_kairos_with_only_seen_is_not_sent(store: Store, project: str) -> None:
    """Also when it names a session that is at work."""
    subscribe(store)
    session(store, 'lead', role='orchestrator')
    for of in (None, 'lead'):
        asks.add(store, KAIROS, 'thing', 'A sign-in stood there.', '', ['Seen'], session=of, says='sign_in')
    pipe = Pipe()
    assert push.send_due(store, pipe) == 0
    assert pipe.sent == []


def test_a_question_answered_before_its_push_went_out_is_not_sent(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    id = worker_asks(store)
    store.set('asks', {'id': id}, answer='Yes', answered=now())
    pipe = Pipe()
    assert push.send_due(store, pipe) == 0
    assert pipe.sent == []


def test_a_device_that_turned_the_switch_off_gets_nothing(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    push.unsubscribe(store, ENDPOINT)
    pipe = Pipe()
    assert push.send_due(store, pipe) == 0
    assert pipe.sent == []


def test_a_session_that_is_over_holds_nothing_up(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1', state='ended')
    worker_asks(store)
    pipe = Pipe()
    assert push.send_due(store, pipe) == 0


def test_a_device_the_push_service_has_dropped_is_forgotten(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    pipe = Pipe(410)
    assert push.send_due(store, pipe) == 0
    assert store.all('SELECT * FROM push_devices') == []
    assert push.send_due(store, pipe) == 0  # nothing is sent to a device that is gone
    assert len(pipe.sent) == 1


def test_a_failed_push_is_tried_again_while_the_question_is_new(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    pipe = Pipe(503, 201)
    assert push.send_due(store, pipe) == 0
    assert push.send_due(store, pipe) == 1
    assert push.send_due(store, pipe) == 0
    assert len(pipe.sent) == 2


def test_a_question_asked_while_the_push_service_refused_for_an_hour_is_sent_once(
    store: Store, project: str
) -> None:
    """After the first minutes it is tried once a minute, not at every round of a few seconds."""
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    began, refused = now(), Pipe(*[503] * 1000)
    for second in range(0, 3600, 5):
        assert push.send_due(store, refused, at=began + second) == 0
    assert 100 < len(refused.sent) < 130  # 60 in the first five minutes, and 55 in the rest of the hour
    pipe = Pipe()
    assert sum(push.send_due(store, pipe, at=began + 3600 + second) for second in range(0, 600, 5)) == 1
    assert len(pipe.sent) == 1


def test_a_question_older_than_a_day_is_not_sent(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    pipe = Pipe()
    assert push.send_due(store, pipe, at=now() + 24 * 3600 + 1) == 0
    assert pipe.sent == []
    assert push.send_due(store, pipe, at=now() + 24 * 3600 - 60) == 1
    assert pipe.sent[0][1]['TTL'] == str(
        24 * 3600
    )  # and the push service keeps it a day for a phone that is off


def test_a_permission_notice_says_it_is_a_permission(store: Store, project: str) -> None:
    device = subscribe(store)
    session(store, 's1')
    asks.add(
        store, Who('agent', 's1', 'thing', 's1'), 'thing', 'May it run tests?', '', ['Allow', 'Deny'],
        kind='permission', session='s1',
    )  # fmt: skip
    pipe = Pipe()
    push.send_due(store, pipe)
    assert device.read(pipe.sent[0][2])['notification']['title'] == 'Thing: permission'


def test_the_notice_is_encrypted_signed_and_says_where_the_question_is(store: Store, project: str) -> None:
    device = subscribe(store)
    session(store, 's1')
    id = worker_asks(store, question='Which of the two tests should go first?')
    pipe = Pipe()
    push.send_due(store, pipe, address=ADDRESS)
    _endpoint, headers, body = pipe.sent[0]
    news = device.read(body)
    assert news == {
        'web_push': 8030,
        'notification': {
            'title': 'Thing: question 1',
            'body': 'Which of the two tests should go first?',
            'tag': id,
            'navigate': f'{ADDRESS}/p/thing/board?ask={id}',
        },
    }
    assert headers['Content-Encoding'] == 'aes128gcm'
    assert headers['Urgency'] == 'high'
    assert b'Which of the two' not in body  # the push service sees no words
    public = push.public_key(store)
    auth = headers['Authorization']
    assert auth.startswith('vapid t=') and auth.endswith(f', k={public}')
    token = auth.removeprefix('vapid t=').split(', k=')[0]
    point = base64.urlsafe_b64decode(public + '==')
    pem = ec.EllipticCurvePublicKey.from_encoded_point(CURVE, point).public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    claims = jwt.decode(token, pem, algorithms=['ES256'], audience='https://push.example.com')
    assert claims['sub'] == push.SUBJECT


def test_the_key_of_the_hub_is_made_once(store: Store) -> None:
    first = push.public_key(store)
    assert push.public_key(store) == first
    assert len(base64.urlsafe_b64decode(first + '==')) == 65


def test_a_device_gives_an_https_address_and_keys_of_a_device(store: Store) -> None:
    good = Device()
    with pytest.raises(Refused):
        push.subscribe(store, 'http://push.example.com/one', b64(good.public), b64(good.secret))
    with pytest.raises(Refused):
        push.subscribe(store, ENDPOINT, 'not a key', b64(good.secret))
    with pytest.raises(Refused):
        push.subscribe(store, ENDPOINT, b64(good.public), b64(good.secret[:8]))
    assert store.all('SELECT * FROM push_devices') == []


def test_a_device_given_again_keeps_its_place(store: Store) -> None:
    device = subscribe(store)
    again = push.subscribe(store, ENDPOINT, b64(device.public), b64(device.secret))
    assert store.all('SELECT id FROM push_devices') == [{'id': again['id']}]


def test_only_the_owner_turns_notices_on(hub: Hub, project: str) -> None:
    device = Device()
    told = device.told()
    assert hub.web.post('/api/push/devices', json=told).status_code == 200
    assert hub.store.one('SELECT COUNT(*) AS n FROM push_devices') == {'n': 1}
    assert hub.web.get('/api/push/key').json() == {'key': push.public_key(hub.store)}
    agent = hub.key('agent', project=project)
    assert hub.web.post('/api/push/devices', json=told, headers=agent).status_code == 403
    assert hub.web.get('/api/push/key', headers=agent).status_code == 403
    stranger = TestClient(hub.web.app, headers={'X-Kairos': '1'})
    assert stranger.post('/api/push/devices', json=told).status_code == 401
    assert hub.web.post('/api/push/devices/off', json={'endpoint': ENDPOINT}).status_code == 200
    assert hub.store.all('SELECT * FROM push_devices') == []


def test_the_hub_says_whether_it_still_holds_a_device(hub: Hub, project: str) -> None:
    device = Device()
    held = {'endpoint': ENDPOINT}
    assert hub.web.get('/api/push/devices/held', params=held).json() == {'on': False}
    assert hub.web.post('/api/push/devices', json=device.told()).status_code == 200
    assert hub.web.get('/api/push/devices/held', params=held).json() == {'on': True}
    agent = hub.key('agent', project=project)
    assert hub.web.get('/api/push/devices/held', params=held, headers=agent).status_code == 403
    hub.web.post('/api/push/devices/off', json=held)
    assert hub.web.get('/api/push/devices/held', params=held).json() == {'on': False}


def test_the_page_has_its_worker_at_the_root(hub: Hub) -> None:
    answer = hub.web.get('/sw.js')
    assert answer.status_code == 200
    assert answer.headers['content-type'].startswith('text/javascript')
    assert 'notificationclick' in answer.text


def test_a_connection_that_fails_is_tried_again_while_the_question_is_new(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    worker_asks(store)
    calls: list[str] = []

    def unreachable(endpoint: str, headers: dict[str, str], body: bytes) -> int:
        calls.append(endpoint)
        raise httpx.ConnectError('the push service does not answer')

    assert push.send_due(store, unreachable) == 0
    assert push.send_due(store, Pipe()) == 1
    assert len(calls) == 1


def test_a_question_answered_while_it_is_sent_is_not_sent(store: Store, project: str) -> None:
    subscribe(store)
    session(store, 's1')
    id = worker_asks(store)
    ask = store.one('SELECT * FROM asks WHERE id = ?', id)
    device = store.one('SELECT * FROM push_devices')
    assert ask is not None and device is not None
    store.set('asks', {'id': id}, answer='Yes', answered=now())  # answered after the round chose it
    pipe = Pipe()
    assert push._send_to(store, pipe, ask, device, ADDRESS) is False
    assert pipe.sent == []


def test_a_key_that_is_no_key_of_a_device_is_refused(store: Store) -> None:
    device = Device()
    with pytest.raises(Refused):
        push.subscribe(store, ENDPOINT, 'ü' * 4, b64(device.secret))  # not even base64
    with pytest.raises(Refused):
        push.subscribe(store, ENDPOINT, b64(b'\x04' + bytes(64)), b64(device.secret))  # not on the curve
    assert store.all('SELECT * FROM push_devices') == []


def test_a_long_question_fits_in_one_message(store: Store, project: str) -> None:
    """A push service refuses more than 4096 bytes, each time again."""
    subscribe(store)
    session(store, 'lead', role='orchestrator')
    worker_asks(store, 'lead', '\U0001f600' * 5000)
    pipe = Pipe()
    assert push.send_due(store, pipe, address=ADDRESS) == 1
    assert len(pipe.sent[0][2]) <= 4096


def test_the_hub_sends_with_its_own_address(
    store: Store, project: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = subscribe(store)
    session(store, 's1')
    id = worker_asks(store)
    sent: list[bytes] = []

    def post(endpoint: str, headers: dict[str, str], content: bytes, timeout: float) -> httpx.Response:
        sent.append(content)
        return httpx.Response(201)

    monkeypatch.setattr(httpx, 'post', post)
    with TestClient(make_hub(Settings(data=tmp_path / 'data', address=ADDRESS), store, ticks=0.05)):
        until(lambda: sent)
    assert device.read(sent[0])['notification']['navigate'] == f'{ADDRESS}/p/thing/board?ask={id}'


# The page's worker, run by Node with a browser made up around it: it gets the
# message, and the notice is tapped.
WORKER = """
const heard = {}, shown = [], opened = [];
const origin = 'https://factory.example.com';
const here = { focus: async () => {}, navigate: async (url) => { opened.push(url); } };
globalThis.self = {
  addEventListener: (name, then) => { heard[name] = then; },
  location: { origin },
  registration: { showNotification: async (title, options) => { shown.push({ title, ...options }); } },
  clients: {
    matchAll: async () => (OPEN ? [here] : []),
    openWindow: async (url) => { opened.push(url); },
  },
};
SCRIPT
const waits = [];
const waitUntil = (one) => waits.push(one);
heard.push({ data: { json: () => (MESSAGE) }, waitUntil });
await Promise.all(waits);
heard.notificationclick({ notification: { close() {}, data: shown[0].data }, waitUntil });
await Promise.all(waits);
console.log(JSON.stringify({ shown, opened }));
"""


@pytest.mark.parametrize('open_window', [True, False])
@pytest.mark.parametrize('address', [ADDRESS, ''])
def test_the_script_opens_the_same_address(
    store: Store, project: str, address: str, open_window: bool
) -> None:
    """For a browser that does not know declarative push. A hub that was told no address of its own is only
    reached on its own machine: the script then opens the question at the address the page came from."""
    device = subscribe(store)
    session(store, 's1')
    id = worker_asks(store)
    pipe = Pipe()
    push.send_due(store, pipe, address=address)
    message = device.read(pipe.sent[0][2])
    assert ('web_push' in message) is bool(address)  # it takes a whole address
    script = (
        WORKER.replace('OPEN', json.dumps(open_window))
        .replace('MESSAGE', json.dumps(message))
        .replace('SCRIPT', (Path(push.__file__).parent / 'sw.js').read_text())
    )
    out = subprocess.run(
        ['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    got = json.loads(out)
    where = f'{ADDRESS}/p/thing/board?ask={id}'
    assert got['opened'] == [where]
    (shown,) = got['shown']
    # `navigate`: where Safari also gives the message to the script, the notice it shows opens by itself too.
    assert (shown['title'], shown['body'], shown['tag'], shown['navigate']) == (
        'Thing: question 1', 'Which one?', id, where,
    )  # fmt: skip
