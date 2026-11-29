"""
providers/tts_edge.py — Microsoft Edge Neural Female TTS for FRIDAY.

Free, zero-API-key neural speech synthesis supporting English, Hindi, Hinglish,
and 70+ languages. Defaults to en-IE-EmilyNeural (authentic Irish FRIDAY tone)
and automatically switches to hi-IN-SwaraNeural on Devanagari Hindi text.
"""
from __future__ import annotations

import asyncio
import io
import re
import subprocess
from importlib.util import find_spec
from typing import AsyncIterator

from . import audio
from .base import DEFAULT_CAPS, Field

EDGE_FRIDAY_VOICES: tuple[tuple[str, str], ...] = (
    ("en-IE-EmilyNeural", "Emily (Irish FRIDAY — Recommended)"),
    ("en-US-AriaNeural", "Aria (Warm Expressive Female)"),
    ("en-US-JennyNeural", "Jenny (Clear Assistant Female)"),
    ("en-GB-SoniaNeural", "Sonia (Poised British Female)"),
    ("hi-IN-SwaraNeural", "Swara (Clear Hindi Female)"),
)


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097F" for ch in text)


def _mp3_to_pcm24k(mp3_bytes: bytes) -> bytes:
    """Decode MP3 bytes to 24 kHz mono 16-bit PCM using miniaudio / av / ffmpeg."""
    if not mp3_bytes:
        return b""
    try:
        import miniaudio  # type: ignore
        decoded = miniaudio.decode(
            mp3_bytes,
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=1,
            sample_rate=audio.SPEAKER_RATE,
        )
        return bytes(decoded.samples)
    except Exception:
        pass

    try:
        import av  # type: ignore
        container = av.open(io.BytesIO(mp3_bytes))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=audio.SPEAKER_RATE)
        out = bytearray()
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                out.extend(rf.to_ndarray().tobytes())
        return bytes(out)
    except Exception:
        pass

    try:
        p = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
             "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(audio.SPEAKER_RATE), "pipe:1"],
            input=mp3_bytes,
            capture_output=True,
            timeout=15,
        )
        if p.returncode == 0 and p.stdout:
            return p.stdout
    except Exception:
        pass

    raise RuntimeError("No MP3 decoder found (install miniaudio, av, or ffmpeg)")


class EdgeFridayTTS:
    def __init__(self, cfg: dict) -> None:
        self.voice = (cfg.get("voice") or "en-IE-EmilyNeural").strip()
        self.pitch = (cfg.get("pitch") or "+0Hz").strip()
        self.rate = (cfg.get("rate") or "+4%").strip()
        self.auto_hindi = str(cfg.get("auto_hindi", "1")).strip() not in ("0", "false", "False")
        self.caps = dict(DEFAULT_CAPS)
        self.caps["audio_out"] = True

    @staticmethod
    def _split_sentences(text: str, max_chars: int = 220) -> list[str]:
        parts = [p.strip() for p in re.split(r"(?<=[.!?।\n])\s+", text.strip()) if p.strip()]
        out: list[str] = []
        for p in parts:
            while len(p) > max_chars:
                cut = p.rfind(" ", 0, max_chars)
                if cut < 40:
                    cut = max_chars
                out.append(p[:cut].strip())
                p = p[cut:].strip()
            if p:
                out.append(p)
        return out

    async def _synth_sentence(self, text: str, voice_id: str) -> bytes:
        import edge_tts  # type: ignore
        comm = edge_tts.Communicate(text, voice=voice_id, pitch=self.pitch, rate=self.rate)
        mp3_buf = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                mp3_buf.extend(chunk["data"])
        return await asyncio.to_thread(_mp3_to_pcm24k, bytes(mp3_buf))

    async def speak(self, text: str, voice: str = "") -> AsyncIterator[bytes]:
        if voice:
            self.voice = voice
        clean = (text or "").strip()
        if not clean:
            return
        for sentence in self._split_sentences(clean):
            use_voice = "hi-IN-SwaraNeural" if (self.auto_hindi and _has_devanagari(sentence)) else self.voice
            pcm = await self._synth_sentence(sentence, use_voice)
            for piece in audio.chunk(pcm):
                yield piece

    def probe(self) -> tuple[bool, str]:
        if find_spec("edge_tts") is None:
            return False, "edge-tts is not installed (run: pip install edge-tts miniaudio)"
        try:
            loop = asyncio.new_event_loop()
            try:
                pcm = loop.run_until_complete(self._synth_sentence("All systems online, sir.", self.voice))
            finally:
                loop.close()
            if not pcm:
                return False, "Edge TTS returned empty audio."
            return True, f"Edge FRIDAY Voice ({self.voice}, {audio.duration_s(pcm, audio.SPEAKER_RATE):.2f}s)"
        except Exception as e:
            return False, str(e)[:140]


def _make(cfg: dict) -> EdgeFridayTTS:
    return EdgeFridayTTS(cfg)


PROVIDER = {
    "id": "edge_tts",
    "kind": "tts",
    "label": "Edge Neural Female (FRIDAY)",
    "hint": "Crisp neural female voice (Irish FRIDAY / Aria / Hindi Swara)",
    "requires": ("edge_tts",),
    "install": "edge-tts miniaudio",
    "catalog": (
        {"id": "edge_tts", "label": "Edge Neural Female (Free Cloud)",
         "note": "free · no API key · crisp English & Hindi",
         "local": False, "values": {}},
    ),
    "needs": (
        Field("voice", "Voice", kind="choice", choices=tuple(v for v, _ in EDGE_FRIDAY_VOICES),
              default="en-IE-EmilyNeural",
              hint="Clear tactical female voices"),
        Field("pitch", "Neural Pitch", kind="text", default="+0Hz", required=False,
              hint="0Hz is natural clear female tone"),
        Field("rate", "Speed Rate", kind="text", default="+4%", required=False,
              hint="Slightly brisk tactical cadence"),
        Field("auto_hindi", "Auto Hindi Female Voice", kind="bool", default="1", required=False,
              hint="Automatically switches to Hindi female voice (SwaraNeural) on Devanagari text"),
    ),
    "caps": {"audio_out": True},
    "factory": _make,
}


def available() -> bool:
    return find_spec("edge_tts") is not None


def choices_for(field_key: str) -> tuple:
    if field_key == "voice":
        return tuple(v for v, _ in EDGE_FRIDAY_VOICES)
    return ()
