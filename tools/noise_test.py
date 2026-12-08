"""
Job-site noise test for the voice commands (method from Li et al. 2022, "The Effect of Different
Occupational Background Noises on Voice Recognition Accuracy").

Runs the app's real Vosk model + command grammar on synthetic speech (several TTS voices) mixed
with different noise types at several loudness levels, then reports accuracy, false triggers on
ordinary chatter, and which commands get confused with each other.

Phrases are read straight from VoiceService.kt, so the test always matches the app.

    python tools/noise_test.py            # full run, writes tools/noise_report.md
    python tools/noise_test.py --quick    # 2 voices, fewer conditions

Needs: pip install vosk edge-tts av numpy scipy
"""
import argparse, asyncio, io, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

import av
import numpy as np
from scipy.signal import butter, sosfilt
from vosk import KaldiRecognizer as Recognizer, Model, SetLogLevel

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "app/src/main/java/com/example/vuzixem/VoiceService.kt"
MODEL = ROOT / "app/src/main/assets/model-en-us"
CACHE = ROOT / "tools/.noise_cache"
REPORT = ROOT / "tools/noise_report.md"
RATE = 16000

VOICES = ["en-US-GuyNeural", "en-US-JennyNeural", "en-US-ChristopherNeural",
          "en-US-AriaNeural", "en-GB-RyanNeural", "en-IN-PrabhatNeural"]

# Ordinary job-site talk. None of these should fire a command.
CHATTER = [
    "hand me the wire nuts", "the breaker is still hot", "go ahead and pull the wire",
    "open the panel cover", "we need a new box here", "close that junction box",
    "send me the drawings", "what time is lunch", "the home run goes to panel b",
    "ask the foreman about it",
]

SNRS = [10, 5, 0, -5]  # dB speech-to-noise. Lower = louder noise.


def load_phrases():
    src = SERVICE.read_text(encoding="utf-8")
    block = src[src.index("val PHRASES = mapOf("):]
    block = block[:block.index(")\n")]
    return dict(re.findall(r'"([^"]+)" to Cmd\.(\w+)', block))


# ---------- speech ----------

def decode(mp3: bytes) -> np.ndarray:
    out = []
    with av.open(io.BytesIO(mp3)) as c:
        rs = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        for frame in c.decode(audio=0):
            for f in rs.resample(frame):
                out.append(f.to_ndarray().ravel())
        for f in rs.resample(None):
            out.append(f.to_ndarray().ravel())
    return np.concatenate(out).astype(np.float32) / 32768.0


async def tts(text, voice) -> np.ndarray:
    import edge_tts
    path = CACHE / f"{voice}__{text.replace(' ', '_')}.npy"
    if path.exists():
        return np.load(path)
    async with TTS_LIMIT:  # the TTS service drops audio when hit with too many requests at once
        for attempt in range(3):
            try:
                buf = b""
                async for chunk in edge_tts.Communicate(text, voice).stream():
                    if chunk["type"] == "audio":
                        buf += chunk["data"]
                break
            except edge_tts.exceptions.NoAudioReceived:
                if attempt == 2:
                    raise
                await asyncio.sleep(2)
    a = decode(buf)
    np.save(path, a)
    return a


# ---------- noise (synthetic stand-ins, seeded) ----------

def band(x, lo, hi):
    return sosfilt(butter(4, [lo, hi], btype="band", fs=RATE, output="sos"), x)


def make_noise(kind, n, rng):
    t = np.arange(n) / RATE
    if kind == "white":  # the paper's control; it found white noise is NOT representative
        x = rng.standard_normal(n)
    elif kind == "drill":  # motor whine with harmonics + wobble + grit
        f0 = 210 * (1 + 0.02 * np.sin(2 * np.pi * 3 * t))
        ph = 2 * np.pi * np.cumsum(f0) / RATE
        x = sum(np.sin(k * ph) / k for k in range(1, 12)) + 0.4 * band(rng.standard_normal(n), 1500, 6000)
    elif kind == "saw":  # high, continuous (the paper's worst case was the high-pitched weeder)
        ph = 2 * np.pi * np.cumsum(2800 * (1 + 0.03 * np.sin(2 * np.pi * 5 * t))) / RATE
        x = np.sin(ph) + 1.5 * band(rng.standard_normal(n), 2000, 7000)
    elif kind == "hammer":  # impacts at irregular intervals, ringing decay
        x = np.zeros(n)
        i = int(rng.uniform(0, 0.3) * RATE)
        while i < n:
            L = min(int(0.25 * RATE), n - i)
            burst = band(rng.standard_normal(L), 300, 5000) * np.exp(-np.arange(L) / (0.03 * RATE))
            x[i:i + L] += burst
            i += int(rng.uniform(0.35, 0.7) * RATE)
    elif kind == "generator":  # low engine rumble + 60 Hz-ish harmonics
        x = sum(np.sin(2 * np.pi * 30 * k * t + rng.uniform(0, 6)) / k for k in range(1, 9))
        x = x + 2 * band(rng.standard_normal(n), 40, 400)
    else:
        raise ValueError(kind)
    return x / (np.sqrt(np.mean(x ** 2)) + 1e-9)


NOISES = ["white", "drill", "saw", "hammer", "generator"]


def mix(speech, kind, snr, rng):
    pad = np.zeros(int(0.4 * RATE), np.float32)
    s = np.concatenate([pad, speech, pad])
    if kind is None:
        return s
    active = speech[np.abs(speech) > 0.02]
    s_rms = np.sqrt(np.mean(active ** 2)) if active.size else 0.1
    noise = make_noise(kind, len(s), rng) * s_rms / (10 ** (snr / 20))
    out = s + noise
    peak = np.max(np.abs(out))
    return out / peak * 0.9 if peak > 0.99 else out


# ---------- recognition ----------

def recognize(rec, audio):
    # One recognizer reused (FinalResult resets it); a new one per clip crashed vosk after ~150.
    rec.AcceptWaveform((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return json.loads(rec.FinalResult()).get("text", "").strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    voices = VOICES[:2] if args.quick else VOICES
    snrs = [10, 0] if args.quick else SNRS

    phrases = load_phrases()
    grammar = json.dumps(list(phrases) + ["[unk]"])
    CACHE.mkdir(exist_ok=True)
    SetLogLevel(-1)
    model = Model(str(MODEL))
    rec = Recognizer(model, RATE, grammar)

    async def all_tts():
        global TTS_LIMIT
        TTS_LIMIT = asyncio.Semaphore(4)
        items = [(p, v) for p in list(phrases) + CHATTER for v in voices]
        clips = await asyncio.gather(*(tts(p, v) for p, v in items))
        return dict(zip(items, clips))
    clips = asyncio.run(all_tts())

    conditions = [("clean", None, None)] + [(f"{k} {s}dB", k, s) for k in NOISES for s in snrs]
    rng = np.random.default_rng(7)
    acc = {}                                # condition -> (correct, total)
    fp = {}                                 # condition -> (false triggers, total chatter)
    confusions = Counter()                  # (said cmd, heard cmd)
    chatter_hits = Counter()                # (chatter line, heard cmd)
    per_cmd = defaultdict(lambda: [0, 0])   # cmd -> [correct, total] over noisy conditions
    by_level = defaultdict(lambda: [0, 0])  # snr -> [correct, total]

    for name, kind, snr in conditions:
        ok = tot = bad = ctot = 0
        for (text, voice), speech in clips.items():
            heard = recognize(rec, mix(speech, kind, snr, rng))
            got = phrases.get(heard)
            if text in phrases:
                want = phrases[text]
                tot += 1; ok += got == want
                if got and got != want:
                    confusions[(want, got)] += 1
                if kind:
                    per_cmd[want][0] += got == want; per_cmd[want][1] += 1
                    by_level[snr][0] += got == want; by_level[snr][1] += 1
            else:
                ctot += 1
                if got:
                    bad += 1; chatter_hits[(text, f"{got} (heard \"{heard}\")")] += 1
        acc[name] = (ok, tot); fp[name] = (bad, ctot)
        print(f"{name:16} accuracy {ok}/{tot} ({ok / tot:.0%})   chatter false triggers {bad}/{ctot}", flush=True)

    lines = ["# Voice command noise test", "",
             f"Method: Li et al. 2022 (occupational noise vs voice recognition), applied to our Vosk grammar.",
             f"{len(voices)} TTS voices x {len(phrases)} command phrases + {len(CHATTER)} chatter lines. "
             "Noise is synthetic (stand-ins for real job-site recordings). SNR = speech vs noise loudness; 0 dB = equally loud.", "",
             "| Condition | Command accuracy | False triggers on chatter |", "|---|---|---|"]
    for name, _, _ in conditions:
        (o, t), (b, c) = acc[name], fp[name]
        lines.append(f"| {name} | {o}/{t} ({o / t:.0%}) | {b}/{c} |")
    lines += ["", "## Accuracy by noise level (all noise types)", "", "| SNR | Accuracy |", "|---|---|"]
    for s in snrs:
        o, t = by_level[s]; lines.append(f"| {s} dB | {o / t:.0%} |")
    lines += ["", "## Per command (noisy conditions only)", "", "| Command | Accuracy |", "|---|---|"]
    for cmd, (o, t) in sorted(per_cmd.items(), key=lambda kv: kv[1][0] / kv[1][1]):
        lines.append(f"| {cmd} | {o / t:.0%} |")
    lines += ["", "## Wrong command fired (said -> heard, count)", ""]
    lines += [f"- {a} -> {b}: {n}" for (a, b), n in confusions.most_common()] or ["- none"]
    lines += ["", "## Chatter that fired a command (line -> command, count)", ""]
    lines += [f"- \"{a}\" -> {b}: {n}" for (a, b), n in chatter_hits.most_common()] or ["- none"]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {REPORT}")


if __name__ == "__main__":
    sys.exit(main())
