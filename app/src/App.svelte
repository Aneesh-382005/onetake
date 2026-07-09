<script lang="ts">
  import { getCurrentWebview } from "@tauri-apps/api/webview";
  import { open } from "@tauri-apps/plugin-dialog";
  import { onMount } from "svelte";
  import { importRecording, onPipeline, onRecordingDone } from "./lib/api";
  import {
    enqueueAnalyze,
    handlePipelineEvent,
    openReview,
    refresh,
    store,
  } from "./lib/jobs.svelte";
  import ControlsBar from "./lib/components/ControlsBar.svelte";
  import Library from "./lib/components/Library.svelte";
  import RecordSetup from "./lib/components/RecordSetup.svelte";
  import Review from "./lib/components/Review.svelte";

  // this bundle serves both windows: the main app and the floating
  // controls bar shown while recording
  const isControls = window.location.hash.includes("controls");

  async function importFile(path: string) {
    const dest = await importRecording(path);
    await refresh();
    enqueueAnalyze(dest);
    openReview(dest);
  }

  async function pickFile() {
    const file = await open({
      multiple: false,
      filters: [{ name: "Video", extensions: ["mp4", "mkv", "webm", "mov", "avi"] }],
    });
    if (typeof file === "string") await importFile(file);
  }

  onMount(() => {
    if (isControls) return;
    const unlistenPipe = onPipeline(handlePipelineEvent);
    const unlistenDone = onRecordingDone(async (path) => {
      await refresh();
      store.view = "library";
      enqueueAnalyze(path);
    });
    const unlistenDrop = getCurrentWebview().onDragDropEvent((e) => {
      if (e.payload.type === "drop" && e.payload.paths.length && store.view !== "review") {
        importFile(e.payload.paths[0]);
      }
    });
    refresh();
    return () => {
      unlistenPipe.then((f) => f());
      unlistenDone.then((f) => f());
      unlistenDrop.then((f) => f());
    };
  });
</script>

{#if isControls}
  <ControlsBar />
{:else}
  <main>
    <header>
      <button class="brand" onclick={() => (store.view = "library")} title="Library">
        <span class="dot"></span>
        <b>onetake</b>
        <span class="tag">record once · publish clean · 100% local</span>
      </button>
      <nav>
        {#if store.view !== "library"}
          <button class="btn btn-ghost" onclick={() => (store.view = "library")}>Library</button>
        {/if}
        {#if store.view !== "record"}
          <button class="btn btn-danger new-rec" onclick={() => (store.view = "record")}>
            <span class="rec-icon"></span>
            New recording
          </button>
        {/if}
      </nav>
    </header>

    {#if store.view === "record"}
      <RecordSetup onpick={pickFile} />
    {:else if store.view === "review" && store.activePath}
      {#key store.activePath}
        <Review path={store.activePath} />
      {/key}
    {:else}
      <Library onrecord={() => (store.view = "record")} />
    {/if}
  </main>
{/if}

<style>
  main {
    height: 100%;
    display: flex;
    flex-direction: column;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--s3) var(--s5);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 15px;
  }
  .dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--accent), var(--accent-2));
  }
  .tag {
    color: var(--muted);
    font-size: 12px;
    margin-left: 6px;
  }
  nav {
    display: flex;
    align-items: center;
    gap: var(--s2);
  }
  .new-rec {
    padding: 7px 14px;
  }
  .rec-icon {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #fff;
  }
</style>
