<script lang="ts">
  import { convertFileSrc } from "@tauri-apps/api/core";
  import { fmtDate, fmtDuration, type RecordingInfo } from "../api";
  import { openReview, store, STAGE_LABELS } from "../jobs.svelte";

  let { onrecord }: { onrecord: () => void } = $props();

  function status(rec: RecordingInfo) {
    const job = store.jobs[rec.path];
    if (job && job.status === "queued") return { label: "Queued", cls: "wait", pct: -1 };
    if (job && job.status === "running")
      return { label: STAGE_LABELS[job.stage] ?? job.stage, cls: "busy", pct: job.pct };
    if (job && job.status === "error") return { label: "Failed", cls: "bad", pct: -1 };
    if (rec.edited) return { label: "Rendered", cls: "good", pct: -1 };
    if (rec.has_edl) return { label: "Ready to review", cls: "good", pct: -1 };
    return { label: "Not processed", cls: "raw", pct: -1 };
  }
</script>

<section class="library">
  {#if store.recordings.length === 0}
    <div class="empty">
      <div class="empty-icon">
        <svg viewBox="0 0 24 24" width="42" height="42" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="3.5" fill="currentColor" stroke="none" /></svg>
      </div>
      <h2>No recordings yet</h2>
      <p class="muted">Hit record. Talk like a human. Publish like a pro.</p>
      <button class="btn btn-primary" onclick={onrecord}>Record your first take</button>
    </div>
  {:else}
    <div class="lib-head">
      <h2>Library <span class="count">{store.recordings.length}</span></h2>
      <p class="muted">Recordings process in the background. Click one to review its cuts.</p>
    </div>
    <div class="grid">
      {#each store.recordings as rec (rec.path)}
        {@const st = status(rec)}
        <button class="card" onclick={() => openReview(rec.path)}>
          <div class="thumb">
            {#if rec.thumb}
              <img src={convertFileSrc(rec.thumb)} alt="" loading="lazy" />
            {:else}
              <div class="thumb-fallback"></div>
            {/if}
            <span class="duration">{fmtDuration(rec.duration)}</span>
            {#if st.cls === "busy"}
              <div class="thumb-progress bar"><div class="fill" style="width:{st.pct * 100}%"></div></div>
            {/if}
          </div>
          <div class="meta">
            <div class="title" title={rec.name}>{rec.name.replace(/\.[^.]+$/, "")}</div>
            <div class="row">
              <span class="muted">{fmtDate(rec.modified)}</span>
              <span class="chip {st.cls}">
                {#if st.cls === "busy"}<span class="spin"></span>{/if}
                {st.label}
              </span>
            </div>
          </div>
        </button>
      {/each}
    </div>
  {/if}
</section>

<style>
  .library {
    flex: 1;
    overflow-y: auto;
    padding: var(--s5) var(--s5) var(--s6);
    min-height: 0;
  }
  .lib-head {
    margin-bottom: var(--s4);
  }
  .lib-head h2 {
    font-size: 17px;
  }
  .count {
    color: var(--muted);
    font-weight: 500;
    font-size: 14px;
    margin-left: 4px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: var(--s4);
  }
  .card {
    text-align: left;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    overflow: hidden;
    transition: border-color var(--t-fast), transform var(--t-fast), box-shadow var(--t-fast);
  }
  .card:hover {
    border-color: var(--border-strong);
    transform: translateY(-2px);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
  }
  .card:active {
    transform: translateY(0);
  }
  .thumb {
    position: relative;
    aspect-ratio: 16 / 9;
    background: #000;
  }
  .thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .thumb-fallback {
    width: 100%;
    height: 100%;
    background: linear-gradient(135deg, var(--panel-2), var(--panel-3));
  }
  .duration {
    position: absolute;
    right: var(--s2);
    bottom: var(--s2);
    background: rgba(0, 0, 0, 0.72);
    padding: 1px 7px;
    border-radius: 5px;
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
  }
  .thumb-progress {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    border-radius: 0;
  }
  .meta {
    padding: var(--s3);
    display: flex;
    flex-direction: column;
    gap: var(--s1);
  }
  .title {
    font-weight: 600;
    font-size: 13px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--s2);
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 9px;
    border-radius: 20px;
    white-space: nowrap;
  }
  .chip.good {
    color: var(--ok);
    background: color-mix(in srgb, var(--ok) 12%, transparent);
  }
  .chip.busy {
    color: var(--accent-2);
    background: color-mix(in srgb, var(--accent-2) 12%, transparent);
  }
  .chip.wait,
  .chip.raw {
    color: var(--muted);
    background: var(--panel-2);
  }
  .chip.bad {
    color: var(--filler);
    background: color-mix(in srgb, var(--filler) 12%, transparent);
  }
  .chip .spin {
    width: 10px;
    height: 10px;
  }
  .empty {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--s3);
    text-align: center;
  }
  .empty-icon {
    color: var(--filler);
    opacity: 0.9;
  }
  .empty h2 {
    font-size: 19px;
  }
  .empty .btn {
    margin-top: var(--s2);
  }
</style>
