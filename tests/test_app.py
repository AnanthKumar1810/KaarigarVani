from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from uuid import uuid4
import base64
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.parser import Clarify, amount, parse
from app.speech import Sarvam
from evaluation.replay import replay
from pathlib import Path


@pytest.fixture
def setup(tmp_path):
    db = str(tmp_path / "jobs.sqlite")
    with TestClient(create_app(db, Sarvam(""))) as client:
        yield client, db, f"/api/cards/{uuid4()}"


def send(client, url, transcript, revision, command_id=None, token=None):
    return client.post(url + "/commands", json={
        "transcript": transcript, "expected_revision": revision,
        "command_id": command_id or str(uuid4()), "confirmation_token": token,
    })


def draft(client, url):
    assert send(client, url, "New job for Activa", 0).json()["status"] == "applied"
    assert send(client, url, "Add labour for 250", 1).json()["status"] == "applied"


def test_evaluation_replay(setup):
    client, _, _ = setup
    fixtures = Path(__file__).resolve().parents[1] / "evaluation" / "cases.json"
    result = replay(client, json.loads(fixtures.read_text(encoding="utf-8")))
    assert result["failures"] == []
    assert result["final_due_paise"] == 84950
    assert result["events"] == 15


def test_retry_and_cas(setup):
    client, _, url = setup
    draft(client, url)
    command_id = str(uuid4())
    first = send(client, url, "Payment 100", 2, command_id).json()
    same = send(client, url, "Payment 100", 2, command_id).json()
    assert same == {**first, "replayed": True}
    assert send(client, url, "Payment 150", 2, command_id).status_code == 409
    assert send(client, url, "Payment 100", 2).status_code == 409
    assert client.get(url).json()["paid_paise"] == 10000
    assert send(client, url, "Payment 100", 3).json()["card"]["paid_paise"] == 20000


def test_concurrent_writes(setup):
    client, _, url = setup
    draft(client, url)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda amount: send(client, url, f"Payment {amount}", 2), [50, 75]))
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    assert len(client.get(url + "/events").json()) == 3


def test_confirmation_token_and_restart(setup):
    client, db, url = setup
    draft(client, url)
    proposal = send(client, url, "Set labour to 2500", 2).json()
    token = proposal["card"]["pending"]["token"]
    assert proposal["card"]["total_paise"] == 25000
    assert send(client, url, "confirm", 3).json()["status"] == "clarify"
    assert send(client, url, "Payment 100", 3).json()["status"] == "clarify"
    with TestClient(create_app(db, Sarvam(""))) as restarted:
        result = send(restarted, url, "confirm", 3, token=token).json()
        assert result["card"]["total_paise"] == 250000
        result = send(restarted, url, "undo", 4).json()
        assert result["card"]["total_paise"] == 25000
        assert restarted.get(url + "/events").json()[-1]["details"]["undone_command_id"]


def test_invalid_amount_does_not_touch_events_and_retry_is_stable(setup):
    client, _, url = setup
    draft(client, url)
    command_id = str(uuid4())
    assert send(client, url, "Set labour to 50 or 150", 2, command_id).json()["status"] == "clarify"
    assert len(client.get(url + "/events").json()) == 2
    send(client, url, "Set labour to 150", 2)
    assert send(client, url, "Set labour to 50 or 150", 2, command_id).json()["replayed"]
    assert client.get(url).json()["total_paise"] == 15000


def test_draft_cannot_fall_below_payments(setup):
    client, _, url = setup
    draft(client, url)
    send(client, url, "Payment 250", 2)
    for phrase in ["Remove labour", "Payment 1", "Set labour to 249.99"]:
        result = send(client, url, phrase, 3).json()
        assert result["status"] == "clarify"
        assert result["card"]["due_paise"] == 0


def test_atomic_receipt_failure_rolls_back_event(setup):
    client, db, url = setup
    draft(client, url)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON receipts BEGIN SELECT RAISE(ABORT, 'test'); END")
    with TestClient(create_app(db, Sarvam("")), raise_server_exceptions=False) as failure_client:
        assert send(failure_client, url, "Payment 100", 2).status_code == 500
    assert client.get(url).json()["paid_paise"] == 0
    assert len(client.get(url + "/events").json()) == 2


@pytest.mark.parametrize("raw,fees", [("₹1,250.05",125005), ("two hundred and fifty",25000),
                                      ("రెండు వందల యాభై",25000), ("0.01",1)])
def test_money(raw, fees):
    assert amount(raw) == fees


@pytest.mark.parametrize("raw", ["-50", "50 or 150", "50.001", "1e3", "about 50", "0",
                                 "50 and 20", "50/100", "100000.01"])
def test_refuse_invalid_money(raw):
    with pytest.raises(Clarify):
        amount(raw)


def test_untrusted_composite_and_ambiguous_targets():
    for raw in ["Pay 20 and save", "Do not remove labour", "Remove front brake pads and labour",
                "Remove pads", "Add unknown screw for 150", "Set labour to -50"]:
        with pytest.raises(Clarify):
            parse(raw, ["labour", "front brake pads", "rear brake pads"])


def test_keyless_endpoints_have_explicit_failure(setup):
    client, _, _ = setup
    assert client.get("/api/health").json()["voice"] == "keyless"
    assert client.post("/api/speech/transcribe", files={"file": ("a.wav", b"wave")}).status_code == 503
    assert client.post("/api/speech/speak", json={"message": "Test."}).status_code == 503
    assert client.post("/api/speech/transcribe", files={"file": ("a.exe", b"wave")}).status_code == 415


def test_speech_adapter_request_contract(tmp_path, monkeypatch):
    import httpx
    captured = []
    wav = b"RIFFmockWAVE"
    original = httpx.AsyncClient

    def mock(request):
        captured.append(request)
        assert request.headers["api-subscription-key"] == "stub"
        if request.url.path.endswith("/speech-to-text"):
            assert all(key in request.content for key in [b"saaras:v4", b"codemix", b"te-IN", b"audio/webm"])
            return httpx.Response(200, json={"transcript": "పేమెంట్ 500"})
        payload = json.loads(request.content)
        assert payload["language_code"] == "te-IN"
        assert payload["model"] == "bulbul:v3"
        return httpx.Response(200, json={"audios": [base64.b64encode(wav).decode()]})

    monkeypatch.setattr("app.speech.httpx.AsyncClient", lambda **kw: original(transport=httpx.MockTransport(mock), **kw))
    with TestClient(create_app(str(tmp_path / "test.sqlite"), Sarvam("stub"))) as client:
        result = client.post("/api/speech/transcribe", files={"file": ("x.webm", b"mock")},
                             data={"language": "te-IN"})
        assert result.json() == {"transcript":"పేమెంట్ 500", "source":"sarvam"}
        audio = client.post("/api/speech/speak", json={"message": "బాకీ", "language": "te-IN"})
        assert audio.content == wav
        assert audio.headers["content-type"] == "audio/wav"
    assert len(captured) == 2

