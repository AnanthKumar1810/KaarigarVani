# Voice validation and release checklist

## Verified locally

- Python checks cover integer amounts, ambiguous targets, multiword Telugu aliases, persistence, atomicity, audit replay, stale versions, concurrent edits, retries, confirmations, invalid audio and provider adapter contracts.
- JavaScript turn-policy tests cover a noise-only period and transient spike, a short pause inside speech, a sustained cutoff and cancellation of delayed playback.
- Headless Chromium keyless flow: create a job, add ₹150 parts and ₹300 labour, record ₹200 received, enter a Telugu correction to ₹250 labour, verify persisted ₹400 total and ₹200 due, decode the offline balance audio and reload.
- Headless Chromium voice integration: fake microphone captured and encoded WebM; mocked provider returned a Telugu correction; audio preview was received before confirmation and the old total stayed on screen; approval committed the new total. This does not validate Sarvam on a real microphone.

## Lab result: distinguish acoustic behavior from recognition

The bundled `synthetic-audio-results.jsonl` was produced with a single synthetic English utterance, six conditions and three filters (18 observations). Flite speech was mixed with fixed-seed synthetic noise at +20, +10 and 0 dB SNR, alongside clean speech, noise-only, and noise plus impulse. At 0 dB Silero labeled 64/117 frames as speech with raw audio and 60/117 with FFT denoising at the experiment's 0.55 threshold. All profiles recorded zero speech frames in both non-speech controls. This is frame classification on synthetic signals, not Telugu word or amount accuracy, and does not establish a denoising advantage. Default is therefore still raw and manual; the RMS endpoint and Silero are separately optional.

Repeat with FFmpeg (with Flite), NumPy and ONNX Runtime. Use the official Silero v6 ONNX model from its project or shipped Python package; it is not bundled here.

```sh
python3 -m labs.acoustic --silero /path/to/silero_vad.onnx
```

## Still to validate with a real microphone and key

Use consented Telugu, English and code-mixed samples from multiple speakers. Include near-sounding numbers, long pauses, tool noise, speaker bleed and same-alias parts. Reserve different speakers for final evaluation. Score amount, part and operation separately, count wrong proposals and any unauthorized writes, and report p50/p95 stop-to-final and preview-ready latency by condition. Compare the same recordings with keyterms on/off and raw/bandpass/denoise. Benchmark stage timings independently rather than choosing from the fastest mock. Test a readback interruption, denied mic permission, outage, and stale card in a second tab.

```json
[{"wav":"consented-fixture.wav","ref":"change labour to 250"}]
```

```sh
python3 -m labs.compare_stt manifest.json --send-consented-audio --profiles raw bandpass denoise --ab-keyterms
python3 -m labs.compare_stt manifest.json --send-consented-audio --realtime
```

This tool sends fixture audio to Sarvam on explicit opt-in and may use paid credits. Install `websockets>=14` only for the realtime lab. Realtime replay is paced as PCM in 100 ms chunks, and separate from live browser streaming. No partial can enter the job-card mutation path. Docker was not executed in the development workspace.

## Demonstration sequence

Start with the owner-mechanic hearing a wrong price then correcting it. Show the unsaved review and original ₹450 total, explicit approval, saved ₹400 total and ₹200 due with readback, and reload the card. If using a typed transcript or simulated provider, label that openly; do not present it as a live Telugu mic take. For a live take, use a configured server and subtitles so the amounts are unambiguous.

Positioning: [MechFlow](https://mechflo.in/) advertises multilingual voice job cards and a service-manager/WhatsApp approval workflow. KaarigarVani focuses on one owner-mechanic's reviewable spoken price correction and immediate saved-balance readback. This compares published positioning, not tested feature superiority. Initial pilot: independent two-wheeler workshops; NIC 45403 defines a wider statistical category. No verified national workshop count or forecast is claimed.
