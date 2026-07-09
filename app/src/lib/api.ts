import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export interface Cut {
  start: number;
  end: number;
  reason: string;
  text: string;
  enabled: boolean;
}

export interface TWord {
  text: string;
  start: number;
  end: number;
}

export interface Edl {
  version: number;
  source: string;
  source_duration: number;
  output_duration: number;
  cuts: Cut[];
  transcript: TWord[];
}

export interface PipelineEvent {
  event: "stage" | "progress" | "done" | "error";
  path?: string;
  name?: string;
  stage?: string;
  pct?: number;
  message?: string;
  output?: string;
  source_duration?: number;
  output_duration?: number;
}

export interface RenderResult {
  output: string;
  source_duration: number;
  output_duration: number;
}

export interface RecordingInfo {
  path: string;
  name: string;
  modified: number;
  duration: number;
  thumb: string | null;
  has_edl: boolean;
  edited: string | null;
}

export interface CaptureSource {
  kind: "screen" | "window";
  id: string;
  label: string;
  width: number;
  height: number;
  x: number;
  y: number;
  primary: boolean;
}

export function onPipeline(cb: (e: PipelineEvent) => void): Promise<UnlistenFn> {
  return listen<PipelineEvent>("pipeline", (e) => cb(e.payload));
}

export function onRecordingDone(cb: (path: string) => void): Promise<UnlistenFn> {
  return listen<{ path: string }>("recording-done", (e) => cb(e.payload.path));
}

export async function analyze(path: string): Promise<Edl> {
  return JSON.parse(await invoke<string>("analyze", { path }));
}

export async function applyEdl(
  path: string,
  edl: Edl,
  captions: boolean,
  pauseStyle: string,
): Promise<RenderResult> {
  return (await invoke("apply_edl", {
    path,
    edlJson: JSON.stringify(edl),
    captions,
    pauseStyle,
  })) as RenderResult;
}

export async function listRecordings(): Promise<RecordingInfo[]> {
  return await invoke<RecordingInfo[]>("list_recordings");
}

export async function loadEdl(path: string): Promise<Edl | null> {
  const raw = await invoke<string | null>("load_edl", { path });
  return raw ? JSON.parse(raw) : null;
}

export async function importRecording(path: string): Promise<string> {
  return await invoke<string>("import_recording", { path });
}

export async function listCaptureSources(): Promise<CaptureSource[]> {
  return await invoke<CaptureSource[]>("list_capture_sources");
}

export interface Webcam {
  path: string;
  name: string;
}

export async function listWebcams(): Promise<Webcam[]> {
  return await invoke<Webcam[]>("list_webcams");
}

export async function startRecording(
  capture: string | null,
  webcam: string | null,
  mic: boolean,
): Promise<string> {
  return await invoke<string>("start_recording", { capture, webcam, mic });
}

export async function stopRecording(): Promise<string> {
  return await invoke<string>("stop_recording");
}

/** Mirror of the Python segment builder, for UI predictions. */
export function predictedDuration(edl: Edl, pauseStyle: string): number {
  let saved = 0;
  for (const c of edl.cuts) {
    if (!c.enabled) continue;
    const len = c.end - c.start;
    saved += c.reason === "pause" && pauseStyle === "speedup" ? len - len / 8 : len;
  }
  return Math.max(edl.source_duration - saved, 0);
}

export function fmtDuration(s: number): string {
  const m = Math.floor(s / 60);
  return `${m}:${Math.floor(s % 60)
    .toString()
    .padStart(2, "0")}`;
}

export function fmtTime(s: number): string {
  const m = Math.floor(s / 60);
  return `${m}:${(s % 60).toFixed(1).padStart(4, "0")}`;
}

export function fmtDate(epochSecs: number): string {
  return new Date(epochSecs * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
