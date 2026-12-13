# Near-voice gate probe: synthetic room sounds through the gate into Sarvam realtime STT (no keys printed).
# Offline (no network, needs ./tts-cache/*.wav): `python gate_probe.py offline`
# Live, from backend/ with the keys in env: `PYTHONPATH=. python ../web/qa/gate_probe.py you_plus_near_45 gated_you_plus_near_45 ...`
# Names are the BASE scenarios, or `gated_<name>` to run them through gate_all(). Override constants: GATE="K1=2 RUN=5".
# gate() is a line-for-line port of web/src/voice/gate.ts (rms in 0..1 units, 20 ms frames).
import asyncio, base64, glob, json, math, os, random, struct, sys, time, wave

RATE, F = 16000, 320
P = dict(MIN=0.004, K1=2.2, K2=0.5, DECAY=0.99, HANG=15, LOOK=6, RUN=3)  # = GATE in src/voice/gate.ts
for kv in os.environ.get("GATE", "").split():
    k, v = kv.split("="); P[k] = float(v)


def clip(path):
    b = wave.open(path).readframes(10**8)
    return list(struct.unpack(f"<{len(b)//2}h", b))


voices = [clip(w) for w in sorted(glob.glob("tts-cache/*.wav"))[:12]]


def noise(sec, amp): return [int(random.gauss(0, amp)) for _ in range(int(sec * RATE))]
def hum(sec, amp): return [int(amp * (math.sin(2*math.pi*120*i/RATE) + .5*math.sin(2*math.pi*240*i/RATE))) for i in range(int(sec * RATE))]


def babble(sec, gain):
    random.seed(7)
    n = int(sec * RATE); out = [0] * n
    for v in random.sample(voices, 3):
        off = random.randint(0, 4000); i = 0
        while i < n:
            for s in v:
                if i >= n: break
                if i >= off: out[i] += int(s * gain)
                i += 1
    return out


def mix(a, b):
    n = max(len(a), len(b)); a = a + [0]*(n-len(a)); b = b + [0]*(n-len(b))
    return [max(-32768, min(32767, x + y)) for x, y in zip(a, b)]


def pcm(samples): return struct.pack(f"<{len(samples)}h", *[max(-32768, min(32767, s)) for s in samples])
def frames_of(samples): return [samples[i:i+F] for i in range(0, len(samples), F)]
def rms_of(f): return math.sqrt(sum(x*x for x in f) / max(1, len(f))) / 32768


def gate_flags(samples, p=P, at=0):
    """Which frames pass. Same math as NearVoiceGate in gate.ts. `at`: frame where the idle floor was learned (25 frames)."""
    fr = frames_of(samples); rms = [rms_of(f) for f in fr]
    floor = sum(rms[at:at + 25]) / 25  # what the idle EMA has learned by the time listening starts
    pad = at + 25; fr, rms = fr[pad:], rms[pad:]
    peak = 0.0; hang = 0; run = 0; passed = [False] * len(fr); opened = [False] * len(fr)
    for i, r in enumerate(rms):
        loud = r > max(p["MIN"], p["K1"] * floor, p["K2"] * peak)
        run = run + 1 if loud else 0
        open_ = loud and (run >= p["RUN"] or hang > 0)  # a gate that is already open needs no debounce
        if open_:
            peak = max(r, peak * p["DECAY"]); hang = int(p["HANG"]); opened[i] = True
            for j in range(max(0, i - int(p["LOOK"])), i + 1): passed[j] = True
        else:
            peak *= p["DECAY"]
            if hang: hang -= 1; passed[i] = True
    return fr, [False] * pad + passed, [False] * pad + opened


def gate_all(samples, p=P):
    """gate() for the live probe: the first 25 frames (the floor window) go through untouched, as the idle frames before listening."""
    fr = frames_of(samples)
    rest = [x for f, ok in zip(fr[25:], gate_flags(samples, p)[1][25:]) for x in (f if ok else [0] * len(f))]
    return [x for f in fr[:25] for x in [0] * len(f)] + rest


near = voices[0]  # a clear sentence spoken close to the mic
LEAD = [0] * RATE
TAIL = [0] * (RATE * 6)
def you(g=1.0): return LEAD + [int(s * g) for s in near] + TAIL
def sc_chatter(g): random.seed(1); return babble(10, g)

BASE = {
    "quiet_room": lambda: [0] * RATE * 10,
    "hiss_soft": lambda: (random.seed(1), noise(10, 150))[1],
    "hiss_loud": lambda: (random.seed(1), noise(10, 1500))[1],
    "fan_hum": lambda: hum(10, 1200),
    "far_chatter_20": lambda: sc_chatter(0.20),
    "near_chatter_45": lambda: sc_chatter(0.45),
    "near_chatter_60": lambda: sc_chatter(0.60),
    "you_alone": lambda: you(),
    "you_plus_far_20": lambda: mix(you(), sc_chatter(0.20)),
    "you_plus_near_45": lambda: mix(you(), sc_chatter(0.45)),
    "soft_you_plus_far_20": lambda: mix(you(0.5), sc_chatter(0.20)),
    "soft_you_alone": lambda: you(0.5),
}
# chatter-free reference of the user, to score how much of the voice the gate keeps
for _g in (35, 25, 15):
    BASE[f"soft{_g}_far_20"] = (lambda g=_g: mix(you(g / 100), sc_chatter(0.20)))
    BASE[f"soft{_g}_alone"] = (lambda g=_g: you(g / 100))
USER_OF = {**{f"soft{g}_{k}": g / 100 for g in (35, 25, 15) for k in ("far_20", "alone")}, "you_alone": 1.0, "you_plus_far_20": 1.0, "you_plus_near_45": 1.0, "soft_you_plus_far_20": 0.5, "soft_you_alone": 0.5}


def worst_open(s):
    """Chatter alone: frames that open the gate, over every 1 s start of the listen (floor learned from the 0.5 s before)."""
    return [sum(gate_flags(s, P, at)[2]) for at in range(0, 400, 50)]


def offline():
    print(f"params {P}")
    print(f"{'scenario':26} {'open frames':>11} {'voice kept':>10}")
    for name, build in BASE.items():
        s = build(); fr, passed, opened = gate_flags(s)
        line = f"{name:26} {sum(opened):11d}"
        if "chatter" in name and "you" not in name: line += "  worst over 8 windows: " + str(max(worst_open(s)))
        if name in USER_OF:
            ufr = frames_of(LEAD + [int(x * USER_OF[name]) for x in near] + TAIL)
            loud = [i for i, f in enumerate(ufr) if rms_of(f) > 0.02]  # frames where the user is clearly speaking
            line += f" {sum(passed[i] for i in loud)}/{len(loud)}"
        print(line)


async def live(names):
    import websockets
    from app.voice import sarvam
    from app.voice.stream import STT_URL, SILENCE_MS
    for name in names:
        gated = name.startswith("gated_")
        s = BASE[name[6:] if gated else name]()
        if gated: s = gate_all(s)
        key = sarvam.active_key(); t0 = time.time(); events = []
        async with websockets.connect(STT_URL.format(silence=SILENCE_MS), additional_headers={"api-subscription-key": key}, open_timeout=5) as stt:
            async def reader():
                async for raw in stt:
                    m = json.loads(raw); e = m.get("event")
                    if e in ("vad.speech_start", "vad.speech_end", "transcript.final", "error"):
                        events.append((round(time.time() - t0, 1), e, (m.get("text") or m.get("message") or "")[:70]))
            r = asyncio.create_task(reader()); data = pcm(s)
            for i in range(0, len(data), 3200):
                await stt.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(data[i:i+3200]).decode()}))
                await asyncio.sleep(0.1)
            await asyncio.sleep(2.5); r.cancel()
        starts = sum(1 for e in events if e[1] == "vad.speech_start"); finals = [e for e in events if e[1] == "transcript.final"]
        print(f"RESULT {name}: starts={starts} finals={len(finals)} " + " | ".join(f"{e[0]}s {e[2]}" for e in finals), flush=True)


if sys.argv[1:2] == ["offline"]: offline()
else: asyncio.run(live(sys.argv[1:]))
