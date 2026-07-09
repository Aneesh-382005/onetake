"""Detectors: filler words, long pauses, and repeated-sentence retakes.

Each detector returns Cut proposals - time ranges to remove, each with a
reason and the text involved, so the UI can show a reviewable edit list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .transcribe import Word

FILLERS = {"um", "uh", "uhm", "umm", "er", "erm", "ah", "hmm", "mm", "mhm", "hm"}

SENTENCE_END = re.compile(r"[.!?]$")


@dataclass
class Cut:
    start: float
    end: float
    reason: str  # "filler" | "pause" | "retake"
    text: str = ""
    enabled: bool = True  # the human veto switch


@dataclass
class Sentence:
    words: list[Word] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end


def _norm(token: str) -> str:
    return re.sub(r"[^\w']", "", token.lower())


def detect_fillers(words: list[Word]) -> list[Cut]:
    cuts = []
    for w in words:
        if _norm(w.text) in FILLERS:
            cuts.append(Cut(w.start, w.end, "filler", w.text))
    return cuts


def detect_pauses(words: list[Word], total_duration: float, max_pause: float = 1.5) -> list[Cut]:
    """Gaps between consecutive words longer than max_pause. Also handles
    dead air before the first word and after the last."""
    cuts = []
    if not words:
        return cuts
    if words[0].start > max_pause:
        cuts.append(Cut(0.0, words[0].start, "pause", "(lead-in silence)"))
    for a, b in zip(words, words[1:]):
        gap = b.start - a.end
        if gap > max_pause:
            cuts.append(Cut(a.end, b.start, "pause", f"({gap:.1f}s silence)"))
    if total_duration - words[-1].end > max_pause:
        cuts.append(Cut(words[-1].end, total_duration, "pause", "(trailing silence)"))
    return cuts


def split_sentences(words: list[Word], gap_break: float = 1.2) -> list[Sentence]:
    """Sentence boundaries at punctuation or long inter-word gaps."""
    sentences: list[Sentence] = []
    cur = Sentence()
    for i, w in enumerate(words):
        if _norm(w.text) in FILLERS:
            continue  # fillers shouldn't pollute similarity
        cur.words.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if SENTENCE_END.search(w.text) or (nxt and nxt.start - w.end > gap_break):
            if cur.words:
                sentences.append(cur)
                cur = Sentence()
    if cur.words:
        sentences.append(cur)
    return sentences


def detect_retakes(
    words: list[Word],
    similarity: float = 0.82,
    window: int = 3,
    min_words: int = 4,
) -> list[Cut]:
    """A sentence followed (within `window` sentences) by a near-duplicate is
    a flubbed take - cut the earlier one, keep the last attempt."""
    sentences = [s for s in split_sentences(words) if len(s.words) >= min_words]
    if len(sentences) < 2:
        return []

    from model2vec import StaticModel

    model = StaticModel.from_pretrained("minishlab/potion-base-8M")
    import numpy as np

    emb = model.encode([s.text for s in sentences])
    emb = emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)

    cuts = []
    for i, s in enumerate(sentences):
        for j in range(i + 1, min(i + 1 + window, len(sentences))):
            if float(emb[i] @ emb[j]) >= similarity:
                cuts.append(Cut(s.start, s.end, "retake", s.text))
                break
    return cuts
