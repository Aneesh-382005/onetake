"""Render segments into the final video with single-take transitions.

Three tricks make cuts invisible:
- punch-zoom: the frame alternates ~4.5% zoom across every hard cut, so a
  jump-cut reads as an intentional camera punch-in
- speed-ramp: pause segments are fast-forwarded (continuous motion, no cut)
- micro-fades: 20 ms audio fades at every boundary so joins never click
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from .edl import Segment
from .transcribe import probe_video

ZOOM = 1.045
AFADE = 0.02

CAPTION_STYLE = (
    "FontName=DejaVu Sans,FontSize=15,Bold=1,PrimaryColour=&H00FFFFFF,"
    "BorderStyle=4,BackColour=&H66000000,Outline=0,Shadow=0,MarginV=30"
)


def _even(n: float) -> int:
    return int(n / 2) * 2


def _atempo_chain(speed: float) -> str:
    """atempo caps at 2.0 per instance - chain them for higher factors."""
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    parts.append(f"atempo={speed:.4f}")
    return ",".join(parts)


def build_filter(
    segments: list[Segment], width: int, height: int, srt: Path | None = None
) -> str:
    cw, ch = _even(width / ZOOM), _even(height / ZOOM)
    lines = []
    zoomed = False
    prev_end = None
    for i, s in enumerate(segments):
        # a gap in source time = a hard cut happened here -> toggle the punch
        if prev_end is not None and s.start > prev_end + 0.001:
            zoomed = not zoomed
        prev_end = s.end

        v = [f"trim=start={s.start:.3f}:end={s.end:.3f}", "setpts=PTS-STARTPTS"]
        if s.speed != 1.0:
            v.append(f"setpts=PTS/{s.speed:.4f}")
        if zoomed:
            v.append(f"crop={cw}:{ch}")
            v.append(f"scale={width}:{height}:flags=lanczos")
        v.append("setsar=1")  # crop+scale skews SAR slightly; concat demands uniformity
        v.append("format=yuv420p")
        lines.append(f"[0:v]{','.join(v)}[v{i}];")

        out_dur = s.out_duration
        fade = min(AFADE, out_dur / 4)
        a = [f"atrim=start={s.start:.3f}:end={s.end:.3f}", "asetpts=PTS-STARTPTS"]
        if s.speed != 1.0:
            a.append(_atempo_chain(s.speed))
        a.append(f"afade=t=in:st=0:d={fade:.3f}")
        a.append(f"afade=t=out:st={max(out_dur - fade, 0):.3f}:d={fade:.3f}")
        lines.append(f"[0:a]{','.join(a)}[a{i}];")

    streams = "".join(f"[v{i}][a{i}]" for i in range(len(segments)))
    if srt is not None:
        lines.append(f"{streams}concat=n={len(segments)}:v=1:a=1[vcat][aout];")
        lines.append(f"[vcat]subtitles=filename={srt}:force_style='{CAPTION_STYLE}'[vout]")
    else:
        lines.append(f"{streams}concat=n={len(segments)}:v=1:a=1[vout][aout]")
    return "\n".join(lines)


def render(
    video: Path,
    segments: list[Segment],
    out: Path,
    progress: Callable[[float], None] | None = None,
    srt: Path | None = None,
) -> None:
    if not segments:
        raise ValueError("EDL kept nothing - refusing to render an empty video")

    width, height, _fps = probe_video(video)
    script = Path(tempfile.mkstemp(suffix=".txt", prefix="onetake_fc_")[1])
    script.write_text(build_filter(segments, width, height, srt))
    total_us = sum(s.out_duration for s in segments) * 1e6

    cmd = [
        "ffmpeg", "-y", "-i", str(video),
        "-filter_complex_script", str(script),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats", "-loglevel", "error",
        str(out),
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for line in proc.stdout:
            if progress and line.startswith("out_time_us=") and total_us > 0:
                try:
                    progress(min(int(line.split("=", 1)[1]) / total_us, 1.0))
                except ValueError:
                    pass
        proc.wait()
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed:\n{proc.stderr.read()}")
    finally:
        script.unlink(missing_ok=True)
