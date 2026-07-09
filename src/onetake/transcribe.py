"""Audio extraction and word-level transcription via faster-whisper."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ProgressCb = Callable[[float], None]


@dataclass
class Word:
    text: str
    start: float
    end: float
    probability: float


def extract_audio(video: Path) -> Path:
    """Extract 16 kHz mono WAV for the ASR model."""
    wav = Path(tempfile.mkstemp(suffix=".wav", prefix="onetake_")[1])
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video),
            "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(wav),
        ],
        check=True,
        capture_output=True,
    )
    return wav


def _run_model(model_name: str, wav: Path, device: str):
    from faster_whisper import WhisperModel

    compute = "int8_float16" if device == "cuda" else "int8"
    model = WhisperModel(model_name, device=device, compute_type=compute)
    segments, info = model.transcribe(str(wav), word_timestamps=True, vad_filter=False)
    return segments, info


def transcribe(
    video: Path,
    model_name: str = "large-v3-turbo",
    progress: ProgressCb | None = None,
) -> list[Word]:
    wav = extract_audio(video)
    duration = video_duration(video)

    def collect(device: str) -> list[Word]:
        # segments is a lazy generator: device failures surface mid-iteration,
        # so the whole loop lives inside the caller's try block
        segments, _ = _run_model(model_name, wav, device)
        words: list[Word] = []
        for seg in segments:
            for w in seg.words or []:
                words.append(Word(w.word.strip(), w.start, w.end, w.probability))
            if progress and duration > 0:
                progress(min(seg.end / duration, 1.0))
        return words

    try:
        try:
            return collect("cuda")
        except Exception:
            # cuDNN/CUDA missing or OOM - CPU is slower but always works
            return collect("cpu")
    finally:
        wav.unlink(missing_ok=True)


def video_duration(video: Path) -> float:
    out = subprocess.run(
        [
            "ffprobe", "-v", "quiet", "-show_entries", "format=duration",
            "-of", "csv=p=0", str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(out.stdout.strip())


def probe_video(video: Path) -> tuple[int, int, float]:
    """(width, height, fps) of the first video stream."""
    out = subprocess.run(
        [
            "ffprobe", "-v", "quiet", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-of", "csv=p=0", str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    w, h, rate = out.stdout.strip().split(",")
    num, _, den = rate.partition("/")
    fps = float(num) / float(den or 1)
    return int(w), int(h), fps
