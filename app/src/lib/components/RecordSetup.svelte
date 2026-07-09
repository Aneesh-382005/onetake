<script lang="ts">
  import { onMount } from "svelte";
  import {
    listCaptureSources,
    listWebcams,
    startRecording,
    type CaptureSource,
    type Webcam,
  } from "../api";

  let { onpick }: { onpick: () => void } = $props();

  let sources = $state<CaptureSource[]>([]);
  let captureChoice = $state("");
  let webcams = $state<Webcam[]>([]);
  let webcamChoice = $state("");
  let micOn = $state(true);
  let error = $state("");
  let starting = $state(false);

  let screens = $derived(sources.filter((s) => s.kind === "screen"));
  let windows = $derived(sources.filter((s) => s.kind === "window"));

  function key(s: CaptureSource): string {
    return `${s.kind}:${s.id}`;
  }

  async function begin() {
    if (starting) return;
    starting = true;
    error = "";
    try {
      await startRecording(captureChoice || null, webcamChoice || null, micOn);
    } catch (e) {
      error = String(e);
    }
    starting = false;
  }

  onMount(() => {
    listCaptureSources()
      .then((s) => {
        sources = s;
        const primary = s.find((x) => x.primary) ?? s.find((x) => x.kind === "screen");
        captureChoice = primary ? key(primary) : "";
      })
      .catch((e) => (error = String(e)));
    listWebcams().then((cams) => {
      webcams = cams;
      if (cams.length) webcamChoice = cams[0].path;
    });
  });
</script>

<section class="setup-wrap">
  <div class="setup-card">
    <button class="record-btn" onclick={begin} disabled={starting} title="Start recording">
      <span class="record-btn-inner"></span>
    </button>
    <h1>Start recording</h1>
    <p class="muted sub">Flub a line? Just say it again. onetake keeps your last attempt.</p>

    <div class="fields">
      <label class="field">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/></svg>
        <span class="field-name">Capture</span>
        <select bind:value={captureChoice}>
          <optgroup label="Screens">
            {#each screens as s}
              <option value={key(s)}>{s.label}{s.primary ? " · primary" : ""}</option>
            {/each}
          </optgroup>
          {#if windows.length}
            <optgroup label="Windows">
              {#each windows as w}
                <option value={key(w)}>{w.label}</option>
              {/each}
            </optgroup>
          {/if}
        </select>
      </label>

      <label class="field">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 7l-7 5 7 5V7z"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>
        <span class="field-name">Camera</span>
        <select bind:value={webcamChoice}>
          <option value="">Off</option>
          {#each webcams as cam}
            <option value={cam.path}>{cam.name} ({cam.path})</option>
          {/each}
        </select>
      </label>

      <label class="field">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10v1a7 7 0 0 0 14 0v-1M12 18v4"/></svg>
        <span class="field-name">Microphone</span>
        <select
          value={micOn ? "on" : "off"}
          onchange={(e) => (micOn = e.currentTarget.value === "on")}
        >
          <option value="on">Default microphone</option>
          <option value="off">Off</option>
        </select>
      </label>
    </div>

    <button class="btn-ghost open-link" onclick={onpick}>or open an existing video…</button>
    {#if error}<div class="error-box">{error}</div>{/if}
  </div>
</section>

<style>
  .setup-wrap {
    flex: 1;
    display: grid;
    place-items: center;
    padding: var(--s6);
  }
  .setup-card {
    width: min(520px, 92%);
    padding: var(--s6) 44px var(--s5);
    border: 1px solid var(--border);
    border-radius: var(--r-lg);
    background: var(--panel);
    text-align: center;
    display: flex;
    flex-direction: column;
    gap: var(--s3);
  }
  h1 {
    font-size: 21px;
  }
  .sub {
    margin-top: -6px;
  }
  .record-btn {
    width: 76px;
    height: 76px;
    border-radius: 50%;
    border: 3px solid color-mix(in srgb, var(--filler) 55%, transparent);
    display: grid;
    place-items: center;
    margin: 0 auto;
    transition: border-color var(--t-fast), transform var(--t-fast);
  }
  .record-btn:hover:not(:disabled) {
    border-color: var(--filler);
    transform: scale(1.05);
  }
  .record-btn:active:not(:disabled) {
    transform: scale(0.98);
  }
  .record-btn-inner {
    width: 54px;
    height: 54px;
    border-radius: 50%;
    background: var(--filler);
    transition: border-radius var(--t-fast);
  }
  .record-btn:hover:not(:disabled) .record-btn-inner {
    border-radius: 14px;
  }
  .fields {
    display: flex;
    flex-direction: column;
    gap: var(--s2);
    text-align: left;
    margin-top: var(--s2);
  }
  .field {
    display: flex;
    align-items: center;
    gap: var(--s3);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    padding: 10px var(--s3);
    color: var(--muted);
    cursor: pointer;
    transition: border-color var(--t-fast), background var(--t-fast);
  }
  .field:hover {
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .field:focus-within {
    border-color: var(--accent);
  }
  .field svg {
    flex-shrink: 0;
  }
  .field-name {
    width: 84px;
    font-size: 12px;
    flex-shrink: 0;
  }
  .field select {
    flex: 1;
    background: transparent;
    color: var(--text);
    border: none;
    outline: none;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    min-width: 0;
  }
  .field select option {
    background: var(--panel-2);
    color: var(--text);
  }
  .open-link {
    align-self: center;
    font-size: 12.5px;
  }
</style>
