# Validation results

The production React build was served by FastAPI against a local SQLite database on Windows.

| Check | Observed result |
| --- | --- |
| Python suite | 23 passed, with one AnyIO deprecation warning from Starlette’s test client |
| Transcript replay against Uvicorn | 21 of 21 passed. 12 English, 9 Telugu or mixed. The final card had 15 events and ₹849.50 due. Median local request time was 10.2 ms, excluding audio and browser time. |
| Browser at 393 CSS pixels | Created an Activa card, edited charges using Telugu and English text, clarified an ambiguous edit, recorded a payment, undid and restored it, reloaded during confirmation, and finalized with ₹400 due. No horizontal overflow or page errors. |
| Browser microphone integration | Chromium’s fake microphone produced a WebM payload. A stub response filled the editable transcript. Running the corrected transcript created a job card in SQLite. |
| Sarvam adapters | Tests intercepted outbound requests to Saaras v4 and Bulbul v3 and checked request fields and returned audio bytes. No API key was available. Live recognition, playback, provider latency, and noisy workshop accuracy remain unmeasured. |
| Docker | Configuration supplied. Docker was unavailable in this session. |

The transcript cases are synthetic and exercise the parser and ledger. Run the consented clip harness in the README to evaluate real speech against expected actions, parts, and amounts.

The supplied source ZIP is a separate standard-library prototype with optional acoustic labs. Its results and screenshots were kept separate from the checks above.
