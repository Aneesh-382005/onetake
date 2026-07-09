"""Captions: remap word timings from source time to output time, write SRT.

After cuts and speed-ramps, output time != source time. Words that fall
inside removed regions disappear with the cut; words inside speed-ramped
regions compress with it.
"""

from __future__ import annotations

from pathlib import Path

from .edl import Segment
from .transcribe import Word

MAX_LINE_CHARS = 42
MAX_LINE_SECONDS = 3.5
LINE_GAP_BREAK = 0.8


def remap(t: float, segments: list[Segment]) -> float | None:
    """Source time -> output time, or None if t was cut out."""
    acc = 0.0
    for s in segments:
        if t < s.start:
            return None
        if t <= s.end:
            return acc + (t - s.start) / s.speed
        acc += s.out_duration
    return None


def remap_words(words: list[Word], segments: list[Segment]) -> list[Word]:
    out = []
    for w in words:
        # cut-boundary padding means a removed word's endpoints can still land
        # in kept segments - the midpoint is the honest test
        if remap((w.start + w.end) / 2, segments) is None:
            continue
        start = remap(w.start, segments)
        end = remap(w.end, segments)
        if start is None:
            start = max(0.0, (end or 0) - 0.2)
        if end is None:
            end = start + 0.2
        out.append(Word(w.text, start, end, w.probability))
    return out


def group_lines(words: list[Word]) -> list[tuple[float, float, str]]:
    lines: list[tuple[float, float, str]] = []
    cur: list[Word] = []
    for w in words:
        if cur:
            text_len = sum(len(x.text) + 1 for x in cur)
            too_long = text_len + len(w.text) > MAX_LINE_CHARS
            too_slow = w.end - cur[0].start > MAX_LINE_SECONDS
            gap = w.start - cur[-1].end > LINE_GAP_BREAK
            if too_long or too_slow or gap:
                lines.append((cur[0].start, cur[-1].end, " ".join(x.text for x in cur)))
                cur = []
        cur.append(w)
    if cur:
        lines.append((cur[0].start, cur[-1].end, " ".join(x.text for x in cur)))
    return lines


def _ts(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def write_srt(words: list[Word], segments: list[Segment], path: Path) -> None:
    remapped = remap_words(words, segments)
    blocks = []
    for i, (start, end, text) in enumerate(group_lines(remapped), 1):
        blocks.append(f"{i}\n{_ts(start)} --> {_ts(max(end, start + 0.3))}\n{text}\n")
    path.write_text("\n".join(blocks))
