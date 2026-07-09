<script lang="ts">
  import { onMount } from "svelte";
  import { stopRecording } from "../api";

  let seconds = $state(0);
  let stopping = $state(false);

  function clock(s: number): string {
    const m = Math.floor(s / 60);
    return `${m}:${(s % 60).toString().padStart(2, "0")}`;
  }

  async function stopNow() {
    if (stopping) return;
    stopping = true;
    try {
      await stopRecording();
    } catch {
      stopping = false;
    }
  }

  onMount(() => {
    const t = setInterval(() => (seconds += 1), 1000);
    return () => clearInterval(t);
  });
</script>

<div class="controls-bar" data-tauri-drag-region>
  <span class="rec-dot"></span>
  <span class="clock">{clock(seconds)}</span>
  <button class="btn btn-danger stop" onclick={stopNow} disabled={stopping} title="Stop and process">
    {stopping ? "…" : "Stop"}
  </button>
</div>

<style>
  .controls-bar {
    position: fixed;
    inset: 0;
    display: flex;
    align-items: center;
    gap: var(--s3);
    padding: 0 var(--s3);
    background: #14181f;
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    cursor: grab;
  }
  .controls-bar:active {
    cursor: grabbing;
  }
  .clock {
    font-variant-numeric: tabular-nums;
    font-weight: 700;
    font-size: 15px;
    flex: 1;
  }
  .stop {
    padding: 6px 14px;
    font-size: 12.5px;
  }
</style>
