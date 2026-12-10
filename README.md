# KaarigarVani

## Review the project

Review a bilingual repair-card correction and see when the saved balance changes.

**Try it.** Run `python3 app.py` (Windows `py app.py`) and open `http://localhost:8765/`. Use **Use sample job name**, create the card, then try the example commands. After the correction, the saved card shows ₹400 total, ₹200 paid and ₹200 due.

For a browser-only walkthrough, clone or download the repository and open [`review/index.html`](review/index.html). The example cases require no account or API key.

A voice-first repair job card for an owner-mechanic. Add parts, labour and a payment, correct a price in Telugu or English, then hear the amount due from the saved card. A microphone transcript proposes a change. An explicit review step, not the recognizer, authorizes a write.

The workshop desk interface has a responsive two-column layout on larger screens and a stacked layout on phones. Create or reopen cards on the left, then review saved totals, items, readback and history on the right. The review panel appears whenever a command needs confirmation. The interface uses system font fallbacks and self-hosted assets so it also works without external font services.

## Run it without keys

Requires Python 3.10 or newer. There are no package installs.

```sh
python3 app.py
```

On Windows use `py app.py`. Open **http://localhost:8765/**. Create a card, then click **Add items + payment**, **Correct labour · తెలుగు**, and **Listen to balance**. The final card should show **₹400 total, ₹200 paid, ₹200 due**; reload to confirm SQLite persistence. English audio is synthesized offline from bundled word clips. No-key mode supports typed commands, example transcripts and optional browser recognition if your browser provides it. That recognition may use a browser-vendor service and is not guaranteed to work offline. Telugu audio uses a supported installed device voice or Sarvam; the saved Telugu text is always displayed.

Optional: `docker compose up --build` uses the included loopback-only Compose config and a named data volume. Docker is not needed for the normal path.

## Try the real microphone

On Windows PowerShell set `$env:SARVAM_API_KEY = 'your-local-key'` before running the server. On macOS/Linux set `export SARVAM_API_KEY='your-local-key'`. Keep the key on your machine, never in the frontend, a screenshot or the repository. Use a current Chromium browser on localhost, allow mic access, then record a short command and stop. Recordings go to Sarvam when configured; use a non-sensitive demonstration job label. Sarvam's current product pricing and data terms apply.

1. Say **“Add parts 150; add labour 300; paid 200”** as separate turns if speech-to-text does not supply separators. For each voice proposal, hear or read it, then tap **Confirm and save** or say **“confirm change”**. In Telugu use **“నిర్ధారించు”**. Casual “yes” and “అవును” are ignored.
2. Say **“కూలి 250 కి మార్చు.”** The visible card must stay at ₹450 before approval. Review the new price, confirm, and hear or read the new ₹200 balance from stored values.
3. Say **“బాకీ చెప్పు”** or **“repeat”** to hear it again. Record starts only on request and stops any current readback. Delete/finalize and unusual adjustments require confirmation. Undo is a button or typed command, not a voice mutation.

Other commands: `add engine oil 180`, `change labour to 250`, `increase labour by 10`, `remove brake pads`, `paid 50`, `balance`, `cancel`, `finish`. Fixed catalogue: parts, labour, engine oil, brake cable, clutch cable, brake pads, and their documented UI aliases. For ambiguous “cable” say the full part name. For text batches use semicolons; all changes succeed or all roll back. The app supports a bounded grammar, not arbitrary conversation.

## Voice design and comparison

```text
Push-to-talk / optional acoustic endpointing
  -> Sarvam Saaras v4 codemix + workshop keyterms
  -> bilingual allowlisted parser -> proposal bound to current version
  -> explicit confirmation -> SQLite transaction and audit trail
  -> readback generated from saved numbers -> Bulbul v4 / offline English
```

This adapts [InterviewMirror turn policy](https://github.com/AnanthKumar1810/Interview-mirror-ai/blob/main/rtc_policy.py), [turn lab](https://github.com/AnanthKumar1810/Interview-mirror-ai/blob/main/rtc_turn_lab.py) and [stage timing](https://github.com/AnanthKumar1810/Interview-mirror-ai/blob/main/voice_pipeline.py). The app requests browser echo cancellation, noise suppression and gain control. Starting a new turn cancels in-flight audio playback/loading; a generation guard drops late audio and card versions guard stale proposals. The optional acoustic endpoint uses two RMS thresholds, a minimum speech period and just over one second of silence. Manual stop stays default because long hesitations can be meaningful in monetary speech. Workshop vocabulary is passed as Saaras keyterms, not a guarantee of recognition.

| Option | Setting | Scope |
|---|---|---|
| Raw capture | Default | Browser audio controls; no server filter |
| Speech bandpass | `KV_AUDIO_PROFILE=bandpass` | Optional FFmpeg; 90–7,300 Hz |
| Spectral denoise | `KV_AUDIO_PROFILE=denoise` | Optional FFmpeg FFT denoise; raw fallback if unavailable |
| Silero v6 | `KV_SILERO_MODEL=/path/to/silero_vad.onnx` | Optional NumPy + ONNX Runtime + FFmpeg; post-capture diagnostic only |
| Sarvam realtime | `python -m labs.compare_stt ... --realtime` | Separate opt-in replay evaluation, not the browser default; final events only |

See [voice validation and limits](docs/VALIDATION.md) for the synthetic noise experiment and the real-speech protocol. [Saaras REST](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Bulbul REST](https://docs.sarvam.ai/api-reference/text-to-speech/convert) · [Saaras realtime](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming). LiveKit, InterviewMirror’s semantic interview detector and LLM acknowledgement cache are not required for this app’s push-to-talk interaction and are not in the production path.

## Data and prototype boundary

All prices are integer paise. SQLite persists card edits, review state and compensating undo events. Duplicate request IDs cannot charge twice; stale card versions fail closed. Request fingerprints are digests, not raw transcripts, and the app does not save raw audio. Local data defaults to `data/kaarigar.sqlite3`; use `--db path` for a separate workspace. The audit uses structured actions and does not promise cryptographic immutability. This is a local single-shop prototype, not a public service or a GST invoice/payment processor. Do not expose it externally before adding authentication, authorization and deployment controls. The only outside providers are the configured Sarvam API and opt-in browser voice services.

## Checks

```sh
python3 -m unittest discover -s tests -v
node --test tests/turn.test.mjs
node tests/browser.mjs
node tests/browser.mjs --voice-mock
```

The last two use Node 22+ and Chromium (set `CHROMIUM` if needed). The voice-mock check uses Chromium's fake microphone and a mocked upstream; it verifies integration, not real recognition accuracy.
