# KaarigarVani

A Telugu and English voice-assisted job card for an independent two-wheeler workshop. The mechanic opens a card, speaks charges and corrections, records a payment, and confirms the final balance. Built for the Livelihoods and Small Business theme of Scaler × Wispr Flow Round 2.

## Run locally

Install Python 3.11+ and Node.js 22 LTS. Run from the repository root.

~~~sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS or Linux
# source .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
~~~

Open http://127.0.0.1:8000. The FastAPI server serves the built React app from the same origin. For frontend development, start the backend and run `npm --prefix frontend run dev` in another terminal, then open the URL Vite prints. API documentation is at http://127.0.0.1:8000/docs.

### Keyless mode and Sarvam

- **Keyless** starts with zero credentials. Select a sample transcript or type a command, then select **Run command**. The visible readback comes from the same transaction engine as the live voice path. Playback can use a locally installed browser voice for the selected language when available.
- **Sarvam** uses the server's `SARVAM_API_KEY`. Copy `.env.example` to `.env`, set the key locally, then restart. Tap **Push to talk**, speak one short command, and tap again to stop. Recording stops automatically at 18 seconds. Check or edit the transcript, then run it. Choose Telugu for predominantly Telugu speech and English for predominantly English speech. Provider errors leave typed interaction available. Playback uses Bulbul or an available local voice.
- Microphone and clipboard access require localhost or HTTPS. A phone using a workshop computer's LAN IP needs an HTTPS origin. Raw microphone recordings are forwarded to Sarvam when voice is enabled and are not written to SQLite. Command receipts retain transcripts locally. Use fictional job data for a public demo.
- The app is a single-workshop, trusted local prototype. Keep it bound to loopback for real data. An internet deployment would require authentication, shop isolation, request limits and a retention policy.

### Docker (optional)

~~~sh
docker build -t kaarigarvani .
docker run --rm -p 127.0.0.1:8000:8000 -v kaarigar-data:/data kaarigarvani
~~~

Set the key as an environment variable on your host and pass `-e SARVAM_API_KEY` to `docker run` if needed. The volume persists cards. `KAARIGAR_DB` sets the database path in a non-Docker run.

## Example commands

| Purpose | English | Telugu or mixed |
| --- | --- | --- |
| Create | New job for Activa | కొత్త జాబ్ కార్డ్ Activa |
| Add charge | Add engine oil for 650 | ఇంజిన్ ఆయిల్ ౬౫౦ జోడించు |
| Correct a price | Set labour to 250 | లేబర్ రెండు వందల యాభై చేయి |
| Remove a charge | Remove rear brake pads | వెనుక బ్రేక్ ప్యాడ్లు తీసేయి |
| Record a payment | Record payment of 500.50 | పేమెంట్ ఐదు వందలు |
| Review | Review | మొత్తం చెప్పు |
| Undo | Undo | వెనక్కి తీసుకో |
| Request finalization | Save job card | సేవ్ చేయి |
| Confirm or cancel | Confirm / Cancel | అవును / వద్దు |

Each of the seven catalog entries can appear once per card. Use **Set** to change an existing charge. Speak one intent at a time. Prices accept digits with up to two decimal places, common English number words and a limited set of Telugu number words. Vehicle creation accepts listed two-wheeler model names or a registration. Final cards are available in **Recent cards** and can be copied as a customer summary.

## How edits stay consistent

MediaRecorder → Saaras v4 REST with code-mixed output → editable transcript → catalog grammar → SQLite transaction → deterministic readback → optional Bulbul v3 playback. The bounded grammar is the only action proposer.

- Amounts are stored as integer paise. Payments and reductions cannot make the balance negative.
- A normal charge, payment or price correction updates the draft and returns its exact amount and balance. An unchanged price generates no write to the card.
- Removing an item, changing a price outside 0.2–5× its existing value, or finalizing requires a second action. Confirmation is bound to the pending proposal and its card revision. Ambiguous commands leave the card unchanged. Use the exact target after a clarification.
- SQLite writes the event and retry receipt in one transaction. Identical retries reuse the original result, stale revisions return HTTP 409, and undo appends an event with the original edit ID. A second intentional payment for the same amount uses a new ID. Pending actions persist across reloads. A confirmed finalization locks the card.

## Verification

~~~sh
python -m pytest -q
python -m evaluation.replay
python -m evaluation.replay --url http://127.0.0.1:8000
~~~

The fixture replay uses synthetic transcripts and checks status, financial state, revision and finalization. The optional audio harness compares the recognized action, target and amount with annotated consented clips and reports STT latency. Copy `evaluation/audio-manifest.example.json`, add 10–15 actual English, Telugu and code-mixed recordings under quiet and workshop-noise conditions, and run `python -m evaluation.audio_check path/to/manifest.json` against a Sarvam-enabled server. The result can contain transcripts, so use fictional data.

See [validation results](docs/VALIDATION.md), the [Round 2 pitch deck](docs/KaarigarVani-Round-2.pdf) and the [demo storyboard](docs/DEMO.md).

Provider reference · [Saaras REST](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Bulbul REST](https://docs.sarvam.ai/api-reference/text-to-speech/convert) · [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing).

