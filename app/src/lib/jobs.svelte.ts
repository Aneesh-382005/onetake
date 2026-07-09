/* Global app state + a FIFO pipeline job queue.
   One pipeline job runs at a time (they compete for GPU/CPU); everything
   else in the UI stays interactive. Events from Rust are tagged with the
   recording path, so each card/review tracks its own progress. */

import {
  analyze,
  applyEdl,
  listRecordings,
  loadEdl,
  type Edl,
  type PipelineEvent,
  type RecordingInfo,
  type RenderResult,
} from "./api";

export type View = "record" | "library" | "review";
export type JobKind = "analyze" | "render";
export type JobStatus = "queued" | "running" | "done" | "error";

export interface Job {
  kind: JobKind;
  status: JobStatus;
  stage: string;
  pct: number;
  error?: string;
}

export const store = $state({
  view: "library" as View,
  recordings: [] as RecordingInfo[],
  jobs: {} as Record<string, Job>,
  edls: {} as Record<string, Edl>,
  renders: {} as Record<string, RenderResult>,
  activePath: "",
});

interface QueueItem {
  path: string;
  run: () => Promise<void>;
}

const queue: QueueItem[] = [];
let busy = false;

export async function refresh(): Promise<void> {
  store.recordings = await listRecordings();
}

export function handlePipelineEvent(e: PipelineEvent): void {
  const job = e.path ? store.jobs[e.path] : undefined;
  if (!job || job.status !== "running") return;
  if (e.event === "stage" && e.name) {
    job.stage = e.name;
    job.pct = 0;
  } else if (e.event === "progress" && e.pct !== undefined) {
    job.pct = e.pct;
  }
}

function pump(): void {
  if (busy) return;
  const item = queue.shift();
  if (!item) return;
  busy = true;
  const job = store.jobs[item.path];
  if (job) {
    job.status = "running";
    job.stage = job.kind === "render" ? "render" : "transcribe";
  }
  item
    .run()
    .finally(() => {
      busy = false;
      refresh().catch(() => {});
      pump();
    });
}

function isPending(path: string): boolean {
  const s = store.jobs[path]?.status;
  return s === "queued" || s === "running";
}

export function enqueueAnalyze(path: string): void {
  if (isPending(path)) return;
  store.jobs[path] = { kind: "analyze", status: "queued", stage: "queued", pct: 0 };
  queue.push({
    path,
    run: async () => {
      try {
        store.edls[path] = await analyze(path);
        store.jobs[path] = { kind: "analyze", status: "done", stage: "done", pct: 1 };
      } catch (e) {
        store.jobs[path] = {
          kind: "analyze",
          status: "error",
          stage: "error",
          pct: 0,
          error: String(e),
        };
      }
    },
  });
  pump();
}

export function enqueueRender(
  path: string,
  edl: Edl,
  captions: boolean,
  pauseStyle: string,
): void {
  if (isPending(path)) return;
  store.jobs[path] = { kind: "render", status: "queued", stage: "queued", pct: 0 };
  queue.push({
    path,
    run: async () => {
      try {
        store.renders[path] = await applyEdl(path, edl, captions, pauseStyle);
        store.jobs[path] = { kind: "render", status: "done", stage: "done", pct: 1 };
      } catch (e) {
        store.jobs[path] = {
          kind: "render",
          status: "error",
          stage: "error",
          pct: 0,
          error: String(e),
        };
      }
    },
  });
  pump();
}

/** Open a recording in the review screen; analyze it if it never was. */
export async function openReview(path: string): Promise<void> {
  store.activePath = path;
  store.view = "review";
  if (store.edls[path]) return;
  const existing = await loadEdl(path).catch(() => null);
  if (existing) {
    store.edls[path] = existing;
  } else if (!isPending(path)) {
    enqueueAnalyze(path);
  }
}

export const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  transcribe: "Transcribing",
  detect: "Finding cuts",
  render: "Rendering",
  done: "Ready",
  error: "Failed",
};
