"""Edit decision list: merge cut proposals, build renderable segments.

The EDL is the product's contract: non-destructive, serializable, and every
removal carries a reason plus an `enabled` flag so a human (or the GUI) can
veto it and re-render without re-analyzing.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .detect import Cut
from .transcribe import Word

# Breathing room so cuts don't clip word onsets/offsets.
PAD = 0.06
# Keep-segments shorter than this look like glitches - absorb them.
MIN_KEEP = 0.4
# Fast-forward factor for speed-ramped pauses.
PAUSE_SPEED = 8.0


@dataclass
class Segment:
    start: float
    end: float
    speed: float = 1.0  # 1.0 = keep as-is; >1 = fast-forward (ramped pause)

    @property
    def out_duration(self) -> float:
        return (self.end - self.start) / self.speed


@dataclass
class Edl:
    source: str
    source_duration: float
    cuts: list[Cut] = field(default_factory=list)  # merged, each with .enabled
    transcript: list[Word] = field(default_factory=list)


def merge_cuts(cuts: list[Cut]) -> list[Cut]:
    if not cuts:
        return []
    cuts = sorted(cuts, key=lambda c: c.start)
    merged = [cuts[0]]
    for c in cuts[1:]:
        last = merged[-1]
        if c.start <= last.end + PAD * 2:
            last.end = max(last.end, c.end)
            if c.reason not in last.reason:
                last.reason = f"{last.reason}+{c.reason}"
            last.text = (last.text + " / " + c.text).strip(" /")
        else:
            merged.append(c)
    return merged


def build_segments(
    cuts: list[Cut],
    duration: float,
    pause_style: str = "speedup",  # "speedup" | "cut"
) -> list[Segment]:
    """Timeline → segments. Enabled cuts are removed, except pure pauses,
    which (in speedup style) become fast-forward segments - no cut at all."""
    segments: list[Segment] = []
    pos = 0.0
    for c in (c for c in merge_cuts(cuts) if c.enabled):
        start = max(pos, c.start + PAD if c.reason == "filler" else c.start)
        if start - pos > MIN_KEEP:
            segments.append(Segment(pos, start))
            pos = start
        if c.reason == "pause" and pause_style == "speedup":
            segments.append(Segment(pos, max(pos, c.end), PAUSE_SPEED))
        pos = max(pos, c.end)
    if duration - pos > MIN_KEEP:
        segments.append(Segment(pos, duration))
    return [s for s in segments if s.end - s.start > 0.01]


def save_edl(path: Path, edl: Edl) -> None:
    cuts = merge_cuts(edl.cuts)
    segs = build_segments(cuts, edl.source_duration)
    payload = {
        "version": 2,
        "source": edl.source,
        "source_duration": round(edl.source_duration, 3),
        "output_duration": round(sum(s.out_duration for s in segs), 3),
        "cuts": [
            {**asdict(c), "start": round(c.start, 3), "end": round(c.end, 3)}
            for c in cuts
        ],
        "transcript": [
            {"text": w.text, "start": round(w.start, 3), "end": round(w.end, 3)}
            for w in edl.transcript
        ],
    }
    path.write_text(json.dumps(payload, indent=2))


def load_edl(path: Path) -> Edl:
    data = json.loads(path.read_text())
    return Edl(
        source=data.get("source", ""),
        source_duration=data["source_duration"],
        cuts=[
            Cut(c["start"], c["end"], c["reason"], c.get("text", ""), c.get("enabled", True))
            for c in data["cuts"]
        ],
        transcript=[
            Word(w["text"], w["start"], w["end"], 1.0)
            for w in data.get("transcript", [])
        ],
    )
