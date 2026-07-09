<script lang="ts">
  import { convertFileSrc } from "@tauri-apps/api/core";
  import { fmtTime, predictedDuration, type TWord } from "../api";
  import { enqueueRender, store, STAGE_LABELS } from "../jobs.svelte";

  let { path }: { path: string } = $props();

  let captions = $state(true);
  let pauseStyle = $state("speedup");
  let showOriginal = $state(false);
  let time = $state(0);
  let player = $state<HTMLVideoElement | null>(null);

  let edl = $derived(store.edls[path]);
  let job = $derived(store.jobs[path]);
  let rec = $derived(store.recordings.find((r) => r.path === path));
  let renderRes = $derived(store.renders[path]);
  let editedPath = $derived(renderRes?.output ?? rec?.edited ?? null);
  let processing = $derived(job && (job.status === "queued" || job.status === "running"));
  let analyzing = $derived(processing && job?.kind === "analyze");
  let rendering = $derived(processing && job?.kind === "render");

  let predicted = $derived(edl ? predictedDuration(edl, pauseStyle) : 0);
  let shownDuration = $derived(renderRes?.output_duration ?? predicted);
  let playingEdited = $derived(!!editedPath && !showOriginal);
  let videoSrc = $derived(
    playingEdited && editedPath ? convertFileSrc(editedPath) : convertFileSrc(path),
  );

  const REASON_LABELS: Record<string, string> = {
    filler: "filler",
    pause: "pause",
    retake: "retake",
  };

  let captionLines = $derived.by(() => {
    if (!edl) return [] as { start: number; end: number; text: string }[];
    const lines: { start: number; end: number; text: string }[] = [];
    let cur: TWord[] = [];
    for (const w of edl.transcript) {
      if (cur.length) {
        const len = cur.reduce((n, x) => n + x.text.length + 1, 0);
        const first = cur[0];
        const last = cur[cur.length - 1];
        if (len + w.text.length > 42 || w.end - first.start > 3.5 || w.start - last.end > 0.8) {
          lines.push({ start: first.start, end: last.end, text: cur.map((x) => x.text).join(" ") });
          cur = [];
        }
      }
      cur.push(w);
    }
    if (cur.length)
      lines.push({
        start: cur[0].start,
        end: cur[cur.length - 1].end,
        text: cur.map((x) => x.text).join(" "),
      });
    return lines;
  });

  let liveCaption = $derived(
    !playingEdited
      ? (captionLines.find((l) => time >= l.start && time <= l.end + 0.3)?.text ?? "")
      : "",
  );

  function isCutWord(w: TWord): string | null {
    if (!edl) return null;
    const mid = (w.start + w.end) / 2;
    for (const c of edl.cuts) {
      if (c.enabled && mid >= c.start && mid <= c.end && c.reason !== "pause") return c.reason;
    }
    return null;
  }

  function seek(t: number) {
    showOriginal = true;
    if (player) {
      player.currentTime = t;
      player.play();
    }
  }

  function render() {
    if (edl) enqueueRender(path, $state.snapshot(edl), captions, pauseStyle);
  }
</script>

<section class="review">
  <div class="stage-col">
    <div class="review-bar">
      <div class="crumbs">
        <button class="btn-ghost" onclick={() => (store.view = "library")}>
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M15 18l-6-6 6-6"/></svg>
          Library
        </button>
        <span class="crumb-name" title={rec?.name}>{rec?.name.replace(/\.[^.]+$/, "") ?? ""}</span>
      </div>
      {#if edl}
        <div class="headline-stat">
          <span class="from">{fmtTime(edl.source_duration)}</span>
          <span class="arrow">→</span>
          <span class="to">{fmtTime(shownDuration)}</span>
          <span class="pct-chip">−{Math.round((1 - shownDuration / edl.source_duration) * 100)}%</span>
        </div>
      {/if}
    </div>

    <div class="player-wrap">
      <!-- svelte-ignore a11y_media_has_caption -->
      <video
        bind:this={player}
        src={videoSrc}
        controls
        ontimeupdate={(e) => (time = e.currentTarget.currentTime)}
      ></video>
      {#if liveCaption}
        <div class="cc">{liveCaption}</div>
      {/if}
      {#if editedPath}
        <div class="ab-toggle">
          <button class:active={showOriginal} onclick={() => (showOriginal = true)}>original</button>
          <button class:active={!showOriginal} onclick={() => (showOriginal = false)}>edited</button>
        </div>
      {/if}
    </div>

    {#if edl}
      <div class="timeline" role="presentation">
        {#each edl.cuts as c}
          {#if c.enabled}
            <div
              class="tl-cut {c.reason.split('+')[0]}"
              style="left:{(c.start / edl.source_duration) * 100}%;
                     width:{Math.max(((c.end - c.start) / edl.source_duration) * 100, 0.4)}%"
              title="{c.reason}: {c.text}"
            ></div>
          {/if}
        {/each}
        {#if !playingEdited}
          <div class="playhead" style="left:{(time / edl.source_duration) * 100}%"></div>
        {/if}
      </div>

      <div class="transcript" class:dimmed={playingEdited}>
        {#each edl.transcript as w}
          {@const cut = isCutWord(w)}
          <button
            class="word {cut ?? ''}"
            class:now={!playingEdited && time >= w.start && time < w.end + 0.05}
            onclick={() => seek(w.start)}>{w.text}</button
          >
        {/each}
      </div>
    {:else}
      <div class="pending-note">
        <span class="spin"></span>
        <span>
          {analyzing ? (STAGE_LABELS[job?.stage ?? ""] ?? "Processing") : "Waiting for analysis"}…
          you can watch the raw take meanwhile
        </span>
        {#if analyzing && job}
          <div class="bar note-bar"><div class="fill" style="width:{job.pct * 100}%"></div></div>
        {/if}
      </div>
    {/if}
  </div>

  <aside class="side-col">
    {#if edl}
      <div class="side-head">
        <h3>Proposed cuts <span class="count">{edl.cuts.filter((c) => c.enabled).length}</span></h3>
        <p class="muted">toggle anything the AI got wrong</p>
      </div>

      <div class="cutlist">
        {#if edl.cuts.length === 0}
          <div class="clean-take">
            <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="var(--ok)" stroke-width="2"><path d="M20 6L9 17l-5-5"/></svg>
            <p>Clean take. Nothing to cut.</p>
          </div>
        {/if}
        {#each edl.cuts as c, i}
          <div class="cut-card" class:off={!c.enabled}>
            <button class="cut-main" onclick={() => seek(Math.max(c.start - 1, 0))}>
              <span class="reason {c.reason.split('+')[0]}">{REASON_LABELS[c.reason.split("+")[0]] ?? c.reason}</span>
              <span class="cut-text">{c.text || "…"}</span>
              <span class="cut-time">{fmtTime(c.start)} · {(c.end - c.start).toFixed(1)}s</span>
            </button>
            <label class="switch">
              <input type="checkbox" bind:checked={edl.cuts[i].enabled} />
              <span class="slider"></span>
            </label>
          </div>
        {/each}
      </div>

      <div class="side-foot">
        <label class="opt">
          <input type="checkbox" bind:checked={captions} />
          burn captions into the video
        </label>
        <label class="opt">
          <input
            type="checkbox"
            checked={pauseStyle === "speedup"}
            onchange={(e) => (pauseStyle = e.currentTarget.checked ? "speedup" : "cut")}
          />
          fast-forward pauses (8x) instead of cutting
        </label>
        {#if job?.status === "error"}<div class="error-box">{job.error}</div>{/if}
        {#if rendering && job}
          <div class="bar"><div class="fill" style="width:{job.pct * 100}%"></div></div>
          <p class="muted center">{job.status === "queued" ? "Queued" : "Rendering"}…</p>
        {:else}
          <button class="btn btn-primary" onclick={render}>
            {editedPath ? "Re-render" : "Render single take"}
          </button>
          {#if editedPath}
            <p class="done-path" title={editedPath}>saved: {editedPath.split("/").pop()}</p>
          {/if}
        {/if}
      </div>
    {:else}
      <div class="side-empty">
        <div class="spin big"></div>
        <h3>{STAGE_LABELS[job?.stage ?? "queued"] ?? "Processing"}</h3>
        <p class="muted">Fillers, pauses and retakes will appear here with veto switches.</p>
        {#if job?.status === "running"}
          <div class="bar side-bar"><div class="fill" style="width:{job.pct * 100}%"></div></div>
        {/if}
        {#if job?.status === "error"}<div class="error-box">{job.error}</div>{/if}
      </div>
    {/if}
  </aside>
</section>

<style>
  .review {
    flex: 1;
    display: grid;
    grid-template-columns: 1fr 340px;
    gap: var(--s4);
    padding: var(--s4) var(--s5);
    min-height: 0;
  }
  .stage-col {
    display: flex;
    flex-direction: column;
    gap: var(--s3);
    min-width: 0;
    min-height: 0;
  }
  .review-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--s3);
  }
  .crumbs {
    display: flex;
    align-items: center;
    gap: var(--s2);
    min-width: 0;
  }
  .crumbs .btn-ghost {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 12.5px;
  }
  .crumb-name {
    font-weight: 600;
    font-size: 13px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .headline-stat {
    display: flex;
    align-items: center;
    gap: var(--s2);
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    flex-shrink: 0;
  }
  .from {
    color: var(--muted);
    text-decoration: line-through;
  }
  .arrow {
    color: var(--muted);
  }
  .to {
    color: var(--ok);
  }
  .pct-chip {
    background: color-mix(in srgb, var(--ok) 12%, transparent);
    color: var(--ok);
    border-radius: 20px;
    padding: 1px 9px;
    font-size: 12px;
  }
  .player-wrap {
    position: relative;
    background: #000;
    border-radius: var(--r-md);
    overflow: hidden;
    border: 1px solid var(--border);
  }
  video {
    width: 100%;
    max-height: 50vh;
    display: block;
    background: #000;
  }
  .cc {
    position: absolute;
    bottom: 56px;
    left: 50%;
    transform: translateX(-50%);
    max-width: 80%;
    background: rgba(0, 0, 0, 0.55);
    padding: 4px 14px;
    border-radius: var(--r-sm);
    font-size: 16px;
    font-weight: 600;
    text-align: center;
    pointer-events: none;
  }
  .ab-toggle {
    position: absolute;
    top: var(--s2);
    right: var(--s2);
    display: flex;
    background: rgba(0, 0, 0, 0.6);
    border-radius: var(--r-sm);
    overflow: hidden;
    border: 1px solid var(--border);
  }
  .ab-toggle button {
    padding: 4px 12px;
    font-size: 12px;
    color: var(--muted);
    transition: background var(--t-fast), color var(--t-fast);
  }
  .ab-toggle button:hover {
    color: var(--text);
  }
  .ab-toggle button.active {
    background: var(--accent);
    color: #fff;
  }
  .timeline {
    position: relative;
    height: 26px;
    background: var(--panel-2);
    border-radius: var(--r-sm);
    border: 1px solid var(--border);
    overflow: hidden;
    flex-shrink: 0;
  }
  .tl-cut {
    position: absolute;
    top: 0;
    bottom: 0;
    opacity: 0.85;
  }
  .tl-cut.filler {
    background: var(--filler);
  }
  .tl-cut.pause {
    background: repeating-linear-gradient(45deg, var(--pause), var(--pause) 3px, transparent 3px, transparent 6px);
  }
  .tl-cut.retake {
    background: var(--retake);
  }
  .playhead {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: #fff;
    box-shadow: 0 0 6px rgba(255, 255, 255, 0.7);
  }
  .transcript {
    flex: 1;
    min-height: 56px;
    overflow-y: auto;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    padding: var(--s3) var(--s4);
    line-height: 2;
    transition: opacity var(--t-med);
  }
  .transcript.dimmed {
    opacity: 0.45;
  }
  .word {
    padding: 1px 3px;
    border-radius: 4px;
    color: var(--text);
    font-size: 14px;
    transition: background var(--t-fast);
  }
  .word:hover {
    background: var(--panel-3);
  }
  .word.now {
    background: color-mix(in srgb, var(--accent) 35%, transparent);
  }
  .word.filler,
  .word.retake {
    text-decoration: line-through;
    opacity: 0.75;
  }
  .word.filler {
    color: var(--filler);
  }
  .word.retake {
    color: var(--retake);
  }
  .pending-note {
    display: flex;
    align-items: center;
    gap: var(--s3);
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    padding: var(--s3) var(--s4);
    color: var(--muted);
    font-size: 13px;
  }
  .note-bar {
    flex: 1;
    max-width: 160px;
  }
  .side-col {
    display: flex;
    flex-direction: column;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    min-height: 0;
  }
  .side-head {
    padding: var(--s4) var(--s4) var(--s2);
  }
  .side-head h3 {
    font-size: 14px;
  }
  .count {
    background: var(--panel-2);
    border-radius: 12px;
    padding: 0 8px;
    font-size: 12px;
    color: var(--accent-2);
  }
  .cutlist {
    flex: 1;
    overflow-y: auto;
    padding: var(--s2) var(--s3);
    display: flex;
    flex-direction: column;
    gap: var(--s2);
    min-height: 0;
  }
  .clean-take {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--s2);
    padding: var(--s6) 0;
    color: var(--muted);
    font-size: 13px;
  }
  .cut-card {
    display: flex;
    align-items: center;
    gap: var(--s2);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    padding: var(--s2) var(--s3);
    transition: opacity var(--t-fast), border-color var(--t-fast);
  }
  .cut-card:hover {
    border-color: var(--border-strong);
  }
  .cut-card.off {
    opacity: 0.4;
  }
  .cut-main {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    text-align: left;
    min-width: 0;
  }
  .reason {
    font-size: 10px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    padding: 1px 7px;
    border-radius: 10px;
  }
  .reason.filler {
    background: color-mix(in srgb, var(--filler) 18%, transparent);
    color: var(--filler);
  }
  .reason.pause {
    background: color-mix(in srgb, var(--pause) 18%, transparent);
    color: var(--pause);
  }
  .reason.retake {
    background: color-mix(in srgb, var(--retake) 18%, transparent);
    color: var(--retake);
  }
  .cut-text {
    font-size: 12.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 230px;
  }
  .cut-time {
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .switch {
    position: relative;
    width: 34px;
    height: 20px;
    flex-shrink: 0;
    cursor: pointer;
  }
  .switch input {
    opacity: 0;
    width: 0;
    height: 0;
  }
  .slider {
    position: absolute;
    inset: 0;
    background: var(--border);
    border-radius: 20px;
    transition: background var(--t-fast);
  }
  .slider::before {
    content: "";
    position: absolute;
    width: 14px;
    height: 14px;
    left: 3px;
    top: 3px;
    border-radius: 50%;
    background: #fff;
    transition: transform var(--t-fast);
  }
  .switch input:checked + .slider {
    background: var(--accent);
  }
  .switch input:checked + .slider::before {
    transform: translateX(14px);
  }
  .side-foot {
    border-top: 1px solid var(--border);
    padding: var(--s3) var(--s4) var(--s4);
    display: flex;
    flex-direction: column;
    gap: var(--s3);
  }
  .opt {
    display: flex;
    align-items: center;
    gap: var(--s2);
    font-size: 12.5px;
    color: var(--muted);
    cursor: pointer;
  }
  .opt input {
    accent-color: var(--accent);
    cursor: pointer;
  }
  .center {
    text-align: center;
  }
  .done-path {
    font-size: 11px;
    color: var(--ok);
    text-align: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .side-empty {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--s3);
    padding: var(--s5);
    text-align: center;
  }
  .spin.big {
    width: 26px;
    height: 26px;
    border-width: 3px;
  }
  .side-bar {
    width: 70%;
  }
</style>
