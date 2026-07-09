"""onetake - record in one take, badly; publish a clean video."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .detect import detect_fillers, detect_pauses, detect_retakes
from .edl import Edl, build_segments, load_edl, merge_cuts, save_edl
from .render import render as render_video
from .transcribe import transcribe, video_duration

app = typer.Typer(add_completion=False, help=__doc__)
console = Console()


def _emit(**payload):
    """NDJSON protocol line for the GUI."""
    print(json.dumps(payload), flush=True)


class Reporter:
    """Progress reporting to either a human (rich) or a machine (NDJSON)."""

    def __init__(self, as_json: bool):
        self.as_json = as_json
        self._last = -1.0

    def stage(self, name: str):
        if self.as_json:
            _emit(event="stage", name=name)
        else:
            console.print(f"[dim]› {name}[/]")

    def progress(self, stage: str):
        def cb(pct: float):
            # progress spam throttle: only emit whole-percent changes
            if self.as_json and pct - self._last >= 0.01:
                self._last = pct
                _emit(event="progress", stage=stage, pct=round(pct, 3))

        self._last = -1.0
        return cb


def _render_with_captions(
    input: Path, edl: Edl, output: Path, pause_style: str, captions: bool, rep: Reporter
):
    segments = build_segments(edl.cuts, edl.source_duration, pause_style)
    srt = None
    if captions:
        from .captions import write_srt

        srt = Path(tempfile.mkstemp(suffix=".srt", prefix="onetake_")[1])
        write_srt(edl.transcript, segments, srt)
    rep.stage("render")
    try:
        render_video(input, segments, output, rep.progress("render"), srt)
    finally:
        if srt:
            srt.unlink(missing_ok=True)
    return segments


@app.command()
def process(
    input: Path = typer.Argument(..., exists=True, help="Source recording (any ffmpeg-readable video)"),
    output: Path = typer.Option(None, "-o", help="Edited video path [default: <input>.edited.mp4]"),
    edl_path: Path = typer.Option(None, "--edl", help="Edit-decision-list JSON [default: <input>.edl.json]"),
    model: str = typer.Option("large-v3-turbo", help="Whisper model size"),
    max_pause: float = typer.Option(1.5, help="Silences longer than this get cut or speed-ramped"),
    pause_style: str = typer.Option("speedup", help="'speedup' fast-forwards pauses 8x; 'cut' removes them"),
    captions: bool = typer.Option(False, help="Burn subtitles into the output"),
    fillers: bool = typer.Option(True, help="Remove filler words (um, uh, ...)"),
    pauses: bool = typer.Option(True, help="Handle long pauses"),
    retakes: bool = typer.Option(True, help="Remove flubbed takes (repeated sentences, keep the last)"),
    dry_run: bool = typer.Option(False, help="Analyze and write the EDL, but skip rendering"),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable NDJSON progress on stdout"),
):
    """Analyze INPUT, write an edit decision list, and render the tightened video."""
    rep = Reporter(as_json)
    try:
        output = output or input.with_suffix(".edited.mp4")
        edl_path = edl_path or input.with_suffix(".edl.json")
        duration = video_duration(input)

        rep.stage("transcribe")
        words = transcribe(input, model, rep.progress("transcribe"))

        rep.stage("detect")
        cuts = []
        if fillers:
            cuts += detect_fillers(words)
        if pauses:
            cuts += detect_pauses(words, duration, max_pause)
        if retakes:
            cuts += detect_retakes(words)

        edl = Edl(str(input), duration, merge_cuts(cuts), words)
        save_edl(edl_path, edl)

        if not as_json:
            _print_summary(edl, duration)
            console.print(f"EDL: [cyan]{edl_path}[/]")

        segments = None
        if not dry_run:
            segments = _render_with_captions(input, edl, output, pause_style, captions, rep)
            if not as_json:
                console.print(f"[green bold]✓ {output}[/]")

        out_dur = sum(s.out_duration for s in segments) if segments else None
        if as_json:
            _emit(
                event="done",
                edl=str(edl_path),
                output=str(output) if not dry_run else None,
                source_duration=round(duration, 3),
                output_duration=round(out_dur, 3) if out_dur else None,
                cuts=len(edl.cuts),
            )
    except Exception as e:
        if as_json:
            _emit(event="error", message=str(e))
            raise typer.Exit(1)
        raise


@app.command()
def apply(
    input: Path = typer.Argument(..., exists=True),
    edl_path: Path = typer.Argument(..., exists=True, help="EDL JSON - flip cuts' 'enabled' to veto them"),
    output: Path = typer.Option(None, "-o"),
    pause_style: str = typer.Option("speedup"),
    captions: bool = typer.Option(False),
    as_json: bool = typer.Option(False, "--json"),
):
    """Re-render from a (possibly hand- or GUI-edited) EDL without re-analyzing."""
    rep = Reporter(as_json)
    try:
        output = output or input.with_suffix(".edited.mp4")
        edl = load_edl(edl_path)
        segments = _render_with_captions(input, edl, output, pause_style, captions, rep)
        out_dur = sum(s.out_duration for s in segments)
        if as_json:
            _emit(
                event="done",
                output=str(output),
                source_duration=round(edl.source_duration, 3),
                output_duration=round(out_dur, 3),
            )
        else:
            console.print(f"[green bold]✓ {output}[/] ({edl.source_duration:.0f}s → {out_dur:.0f}s)")
    except Exception as e:
        if as_json:
            _emit(event="error", message=str(e))
            raise typer.Exit(1)
        raise


def _print_summary(edl: Edl, duration: float):
    table = Table(title="Proposed cuts")
    table.add_column("when", justify="right")
    table.add_column("why")
    table.add_column("what", overflow="fold", max_width=60)
    for c in edl.cuts:
        table.add_row(f"{c.start:6.1f}s-{c.end:6.1f}s", c.reason, c.text)
    console.print(table)
    segs = build_segments(edl.cuts, duration)
    kept = sum(s.out_duration for s in segs)
    console.print(
        f"\n[bold]{duration:.0f}s → {kept:.0f}s[/] "
        f"(removed {duration - kept:.0f}s, {100 * (duration - kept) / max(duration, 0.01):.0f}%)"
    )


@app.command()
def version():
    console.print(f"onetake {__version__}")


if __name__ == "__main__":
    app()
