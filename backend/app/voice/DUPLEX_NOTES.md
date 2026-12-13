# Full-duplex voice spike (`?duplex=1`)

Status: working prototype on branch `finale`, off by default. The walkie-talkie path stays the default
and becomes the fallback for the rest of the page session if the socket or a provider fails.

## Recommendation

**Use Sarvam streaming STT, then the existing brain, then Sarvam streaming TTS (Bulbul v4-flash, the same `simran_hi_conversation` voice).**
Do not use Gemini Live for the finale.

- **The rules keep control.** Gemini Live is audio-to-audio: the model decides what to say and says it.
  ASHA Didi's danger flags and money lines must come from rules (`converse_turn`). With Sarvam, the
  transcript goes into the same brain, and the brain's reply text is the only thing spoken.
- **Hindi and Bhojpuri.** Streaming uses the same `saaras:v4` model and `codemix` mode as the current batch STT.
  On our corpus the final transcripts match the batch ones almost word for word (numbers below).
- **One provider and one voice.** The bundled and runtime TTS caches keep working, and so does the current key.
  Gemini Live's free tier sends the data to Google to improve its products, which is wrong for health
  records. On the paid tier, input audio costs $0.005/min and output audio $0.018/min.
- **Latency is good enough.** Most of the remaining wait is the end-of-turn silence (900 ms) that we
  choose. Gemini Live would remove the brain hop, but we need the brain hop.

## What the docs say (read 5 Dec 2026)

Sarvam realtime STT: `wss://api.sarvam.ai/speech-to-text-realtime/ws`
([reference](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws), accessed 2026-12-05)
- `saaras:v4` (default), `language_code=hi-IN`, `mode=codemix|transcribe|verbatim|translit|translate`.
  The mode applies only to the final transcript; partials are always plain transcription.
- Input: mono `linear16` (also mulaw, alaw, linear32) at 16 kHz or 8 kHz, sent as base64 in
  `{"event":"audio_input","audio":...}`. The cap is 16,000 bytes per frame on `stream_type=fast`.
- `stream_type=fast` gives low-latency partials, `balanced` gives better partials, `simulated` gives none.
- Server VAD endpointing is on by default. Tunables: `threshold` (0.3), `prefix_padding_ms` (300),
  `silence_duration_ms` (1000), `min_speech_duration_ms` (250). `endpointing=manual` switches to client
  `speech_start` / `speech_end` / `flush` events.
- Events: `session.begin`, `vad.speech_start` / `vad.speech_end`, `transcript.partial`, `transcript.final`
  (one per utterance), `session.end` (`audio_duration_s` is the billed quantity), and `error`.
- The connection closes after 60 s with no audio (code 1008, `inactivity_timeout`). Browsers can
  authenticate with the subprotocol `api-subscription-key.<key>`. We don't: the key stays on the server.

Sarvam TTS WebSocket: `wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash`
([reference](https://docs.sarvam.ai/api-reference/text-to-speech/stream), accessed 2026-12-05)
- Send `config` first, then `text` (up to 2,500 chars) and `flush`. Audio comes back as base64 chunks;
  `send_completion_event=true` adds a `final` event. Codecs: mp3 (default), linear16, opus, wav, aac and
  more. Sample rates: 8, 16, 22.05 or 24 kHz. The socket closes after 60 s idle.
- Measured: WebSocket handshake ~440 ms, then **first PCM audio 139 ms after `text`**. The prototype
  therefore pre-opens the socket.

Pricing ([pricing](https://docs.sarvam.ai/api/getting-started/pricing), accessed 2026-12-05). Pay-as-you-go
rates, excluding GST:
- STT is ₹0.49/min billed per second, the same rate for REST, realtime and batch. Realtime bills the
  streamed audio (`audio_duration_s`), silence included.
- Bulbul v4-flash TTS is ₹2.00 per 1,000 characters, the same for REST, HTTP streaming and WebSocket.
- Rate limits: realtime STT and TTS WebSocket at 150 req/min each on pay-as-you-go. Opening connections
  in a quick burst can be rejected well below that limit.

Gemini Live ([capabilities](https://ai.google.dev/gemini-api/docs/live-guide),
[pricing](https://ai.google.dev/gemini-api/docs/pricing), accessed 2026-12-05)
- Models: `gemini-4-live`, `gemini-3.8-live`, `gemini-3.1-flash-live-preview`. These are native audio-to-audio
  with server VAD and barge-in: on an interruption the server cancels the generation and sends `interrupted`.
- Input is 16-bit PCM at 16 kHz; output is 24 kHz. Also offered: input and output transcription,
  function calling (including async), and hybrid VAD.
- The free tier costs nothing, but Google uses the data to improve its products.
- Paid: $3/M input audio tokens (~$0.005/min) and $12/M output audio tokens (~$0.018/min).

## How the prototype works

```
mic ─▶ AudioWorklet (16 kHz context, 20 ms frames) ─▶ WS /api/voice/stream ─▶ Sarvam realtime STT
            │ energy VAD while Didi talks (barge-in)        │  partial / final / vad events ─▶ live caption
            ▼                                               ▼
  stop Web Audio, send interrupt          turn ─▶ existing /converse handler (same session, rules decide)
                                                  ▼
                       reply speech: whole-reply cache hit ─▶ send file
                                     else per sentence: cache hit ─▶ file, miss ─▶ Bulbul WS PCM chunks
                                                                    (stored to runtime cache as WAV)
```

- Server code: `backend/app/voice/stream.py`. It is registered on the existing voice router through
  `voice/__init__.py`.
- The server calls the same `converse()` handler as `POST /api/converse`, so deadlines, the session
  table and the confirmation rules don't change.
- WebSockets skip Agent A's HTTP workspace middleware, so the socket reads the workspace from the
  `asha_ws` cookie or the `?ws=` parameter.
- Client: `web/src/voice/duplex.ts` has the same exports as `./voice`. `main.tsx` changes only its import,
  calls `converse()` instead of `api.converse()`, and keeps listening after a barge-in.
- Without `?duplex=1` every function delegates to the classic module.
- An utterance ends after 900 ms of server-VAD silence plus a 300 ms merge window. If speech resumes
  within that window, the two finals join into one turn, which handles "…सात महीने की गर्भवती है। | उसके पैरों में…".
- While Didi talks, no audio goes to Sarvam: it saves cost, and Didi's own voice can't be transcribed
  if echo cancellation leaks. When a barge-in fires, the last 300 ms of audio is sent first, so the
  first syllable isn't lost.

## Measurements (local uvicorn with real keys, 5 Dec 2026)

Docker Desktop wasn't running on this machine. The same app ran under `uvicorn` with `.env` keys and a fresh DB.

**End of speech to first Didi audio, 10 turns per mode, ×2 rounds**
(`qa/duplex_bench.py latency`; JSON in `qa/runs/duplex-latency-*.json`)

| | p50 | p90 | breakdown p50 |
|---|---|---|---|
| duplex round 1 | **1,616 ms** | 3,403 ms | |
| duplex round 2 | **1,736 ms** | 3,575 ms | STT final 1,162 · brain 107 · first audio 16 after reply |
| classic round 1 | 5,763 ms | 7,731 ms | |
| classic round 2 | 5,497 ms | 7,403 ms | 2,200 silence timer + STT 1,000 · brain 31 · TTS 1,969 |

- How each mode was timed:
  - Duplex: from the last sample above −40 dBFS to the first reply audio frame on the socket.
  - Classic: the browser's fixed 2.2 s silence timer, plus `/api/stt`, `/api/converse` and the full `/api/tts` download.
- The runtime TTS cache was emptied before each mode. Bundled audio was used in both.
- The p90 outliers in both modes are Gemini turns (e.g. "Kavita Kumari…": 6.6 s duplex vs 11.9 s classic).
  The brain's model call dominates those turns.
- What duplex removes: about 1.3 s of the fixed silence timer, the upload, and the wait for the whole TTS
  file (first PCM arrives ~140 ms after the text is sent).

**Real app in Chromium with fake capture** (`qa/duplex_browser.py`, 3 runs; logs in `qa/runs/duplex-browser-*`)
- Tap once, then everything is hands-free. Socket opens, live partials show, the final goes to the turn,
  the turn's reply arrives, and audio plays.
- For a rules turn, the reply reached the browser and the first audio was scheduled
  **12–125 ms after the turn result**.
- End of speech to first audio for the second turn (cached reply): ~1.6–1.85 s.
- **Barge-in:** a "नहीं, अभी नहीं" clip landed while Didi was reading the 18 s today list.
  Detection stopped playback in the same task (≤1 ms) in 3 of 3 runs.
  - Reported Web Audio output latency was 51–72 ms. The detector needs 60 ms of loud frames plus up
    to one 20 ms frame, so speech onset to silence is **~130–155 ms**.
  - The barge-in speech was transcribed and answered as the next turn.

**Transcript quality, streaming final vs batch REST, same clips** (`qa/duplex_bench.py quality`)
45 corpus clips (Hindi, Bhojpuri, Hinglish; `qa/runs/duplex-quality-*.json`). CER is the character error
rate against the corpus text, after removing punctuation.

| | mean CER | Bhojpuri (7 clips) | identical to batch |
|---|---|---|---|
| batch `/api/stt` (current) | 0.139 | 0.121 | — |
| streaming final | 0.149 | 0.121 | 36 / 45 |

- **The only real difference is script.** In 2 clips, `codemix` streaming wrote names in Latin script
  ("Ramesh वाली Sunita", "Kavita Kumari") where batch used Devanagari.
  - This is why streaming CER is higher on `danger` and `kavita`.
  - The brain matched both anyway: the Kavita turn opened the right draft in the duplex run.
- The other differences are small. Batch dropped one filler ("उ"); spellings varied ("अंजली", "वो"); one stream
  output wrote "छह" where batch wrote "6"; punctuation differed.
- Both are the same `saaras:v4`. The baseline CER is mostly from synthetic TTS input and "copper T" coming out as "copper tea".
  These are not differences between batch and streaming.

**Cost per minute of conversation (pay-as-you-go, excl. GST)**
- STT is ₹0.49 per streamed minute either way.
  - Classic bills each recording, which includes the 2.2 s tail.
  - Duplex bills only while listening (it streams 0.9 + 0.3 s of tail and nothing while Didi talks).
  - Assuming she speaks or is listened to about half the time: ~₹0.25/min.
- TTS is the same ₹2/1,000 chars on cache misses only. Duplex caches per sentence, so repeated sentences
  inside new replies also hit the cache. About 700 chars per minute of Didi speech gives ~₹1.4/min at worst.
- Net: duplex costs about the same as classic (slightly less STT).
- For comparison, Gemini Live paid would be ~$0.023/min (~₹2/min) for audio both ways, plus the loss
  of rule control.

## What I could not verify

- **A real Android microphone and speaker.**
  - Untested: echo cancellation while Didi plays through the phone speaker.
  - The fixed barge-in energy gate (`max(0.03, 4×noise floor)`) is tuned on desktop fake capture.
  - Also untested: Bluetooth headsets, field noise, and Android output latency (often 100+ ms, which adds to barge-in stop time).
- The Chromium fake-capture runs used synthetic Bulbul speech, not human ASHAs.
- Multi-workspace mode (Agent A's work, not yet committed) through the socket's cookie lookup.
- Render's free tier with long-lived WebSockets (Render supports them; idle spin-down will drop sockets).

## To make it production-ready for 13 Dec (roughly 1.5–2 days)

1. On two real Android phones, calibrate the barge-in threshold against speaker echo, and check that Chrome's
   echo cancellation applies to Web Audio playback (raise `BARGE_FRAMES` or use Sarvam `vad.speech_start` as
   confirmation if it doesn't).
2. Tune `DUPLEX_SILENCE_MS` (900) on real speech. ASHAs pause mid-sentence with fillers. The merge window
   and the brain's filler handling help, but 1,100–1,200 ms may be safer.
3. Tag audio frames with the turn id so late audio from an interrupted turn can't play in the next turn.
4. Reconnect quietly after the 60 s Sarvam idle close. Today the first turn after idle pays ~0.9 s of
   handshakes; open STT and TTS in parallel, or keep-alive only while the app is visible.
5. Bandwidth: PCM is 32 KB/s each way. Use Opus for TTS output and WebCodecs Opus upstream on weak networks.
6. A UI toggle or health-based default instead of the URL flag, plus a log line per turn for STT, brain and TTS latency.
7. Run the qa harness scenarios with `?duplex=1` (confirmations, corrections, duplicates, tour) before turning it on for the demo.

## Never silent (13 Dec)

Probed live: Sarvam's VAD gives no `transcript.final` until ~18 s of nonstop sound, and a fatal `error` event once ended a stream after 8.5 s of audio.
`Session` now keeps the PCM since the last final (cap 20 s) and recovers in this order:
1. Reconnect Sarvam STT once and replay the buffer (the phone's socket stays open). The fatal `code` and `message` are logged.
2. Batch chain on the buffer: `/api/stt` (Sarvam REST, then Gemini STT only for speech-to-text). Sent as a normal `final`.
3. `{"type": "stt_failed"}`: the phone says and shows "Phir se boliye", uses `/api/stt` for 60 s, then retries duplex.
Noise cap: `vad.speech_start` for more than `DUPLEX_MAX_UTTERANCE_SECONDS` (default 8) without a final closes Sarvam's socket, batch-transcribes the buffer, sends it as `final` and reconnects. No Sarvam flush event: `endpointing=manual` would change the whole turn model.
Quota errors still take the old key-rotation path.

## Near-voice gate (13 Dec)

Probed live (Mini, Sarvam realtime): steady hiss and fan hum are ignored, but faint background chatter makes the VAD say speech started and never end, so a speaker with chatter behind got no final in 12 s.
`web/src/voice/gate.ts` (`NearVoiceGate`, used in `frame()` while listening) sends zeros for frames that are not a near voice. Zeros, not skipped frames: the VAD needs the silence, the pace stays real time and the server's noise cap and STT meter keep working.
A frame passes when its RMS beats `max(MIN 0.004, 2.2 x idle floor, 0.5 x decaying peak of passed frames)`, after 3 loud frames in a row (RUN), with the last 6 frames (120 ms lookahead) sent along so the first syllable is kept, then a 300 ms hangover. Barge-in and the echo gate are untouched. `?gate=0` turns the gate off.
`web/qa/gate_probe.py` runs the scenarios (offline gate stats, or live against Sarvam); `web/qa/gate_test.ts` is the unit check.

| scenario (10 s, speaker starts at 1 s) | no gate | gate |
|---|---|---|
| quiet room, soft hiss, loud hiss, fan hum | nothing | nothing |
| far chatter alone (20%) | speech_start, no final | nothing |
| near chatter alone (45%, 60%) | speech_start, no final | nothing |
| speaker alone | final, 5.0 s | final, 4.5 s, correct |
| speaker + far chatter (20%) | no final | final, 5.1 s, correct |
| speaker + near chatter (45%) | no final | final, 5.3 s, one stray word from chatter ("...दिन ही नवंबर") |
| soft speaker (50% gain) + far chatter | no final | final, 5.4 s, one trailing chatter word |
| speaker at 35% gain + far chatter | no final | final, 5.0 s, partly wrong ("आज परीक्षा का दूसरा दिन ही नवजा") |
| speaker at 25% gain + far chatter | speech_start, no final | nothing (taken for chatter) |
| speaker at 15% gain, quiet room | final | final, correct |

Limits: a gate on level cannot separate voices that overlap in time, so chatter at the same moment as the speaker still leaks a word or two. The speaker must be roughly 2x louder than the chatter (each doubling of distance from the mic is -6 dB): at about 1.75x the transcript is partly wrong, at about 1.25x she is not heard and the phone says "phir se boliye". In a quiet room even a speaker at 15% of the clip level passes. The first 120 ms of every turn waits in the lookahead, so a turn ends about 120 ms later. 3x (the lead's first value) zeroed a speaker only 2.2x above chatter. The floor is learned while the mic is idle; chatter that starts while Didi is speaking is only handled by the peak term once the speaker starts.
