//! Real-time screen recording via ffmpeg, Loom style.
//!
//! The webcam self-view is an always-on-top ffplay bubble placed on the
//! recorded screen: the user sees themselves live, and the screen capture
//! picks the bubble up as part of the frame. One consumer of the camera
//! device, no compositing filter, no device-busy conflicts.
//!
//! X11-only for now (x11grab). Wayland needs the PipeWire portal flow and is
//! a follow-up (see DEV.md roadmap).

use serde::Serialize;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Emitter, Manager};

use crate::pipeline_dir;

const BUBBLE_W: i32 = 288;
const BUBBLE_H: i32 = 216;

pub struct RecordingHandle {
    ffmpeg: Child,
    bubble: Option<Child>,
    output: PathBuf,
}

pub struct RecorderState(pub Mutex<Option<RecordingHandle>>);

#[derive(Serialize, Clone)]
pub struct Screen {
    pub name: String,
    pub width: u32,
    pub height: u32,
    pub x: i32,
    pub y: i32,
    pub primary: bool,
}

/// A recordable region: a whole monitor or a single window.
#[derive(Serialize, Clone)]
pub struct CaptureSource {
    pub kind: String, // "screen" | "window"
    pub id: String,   // xrandr output name or X window id
    pub label: String,
    pub width: u32,
    pub height: u32,
    pub x: i32,
    pub y: i32,
    pub primary: bool,
}

fn display() -> String {
    std::env::var("DISPLAY").unwrap_or_else(|_| ":0".into())
}

fn parse_geometry(tok: &str) -> Option<(u32, u32, i32, i32)> {
    // e.g. 2560x1600+0+0
    let (size, rest) = tok.split_once('+')?;
    let (w, h) = size.split_once('x')?;
    let (x, y) = rest.split_once('+')?;
    Some((w.parse().ok()?, h.parse().ok()?, x.parse().ok()?, y.parse().ok()?))
}

#[tauri::command]
pub fn list_screens() -> Result<Vec<Screen>, String> {
    let out = Command::new("xrandr")
        .arg("--current")
        .output()
        .map_err(|e| format!("xrandr not available: {e}"))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let mut screens = Vec::new();
    for line in text.lines() {
        if !line.contains(" connected") {
            continue;
        }
        let name = line.split_whitespace().next().unwrap_or_default().to_string();
        if let Some((width, height, x, y)) = line.split_whitespace().find_map(parse_geometry) {
            screens.push(Screen {
                name,
                width,
                height,
                x,
                y,
                primary: line.contains(" primary"),
            });
        }
    }
    if screens.is_empty() {
        return Err("no connected screens found".into());
    }
    Ok(screens)
}

/// Parse one `xwininfo -root -tree` client line:
///   0x2a00003 "title": ("class" "Class")  1360x860+14+49  +50+119
/// Size comes from the relative geometry token, position from the
/// absolute one at the end.
fn parse_tree_line(line: &str) -> Option<(String, String, u32, u32, i32, i32)> {
    let trimmed = line.trim_start();
    let id = trimmed.split_whitespace().next()?;
    if !id.starts_with("0x") {
        return None;
    }
    let title = trimmed.split('"').nth(1)?.to_string();
    let toks: Vec<&str> = trimmed.split_whitespace().collect();
    let rel = toks.iter().rev().nth(1)?;
    let abs = toks.last()?;
    let (w, h, _, _) = parse_geometry(rel)?;
    let (ax, ay) = abs.strip_prefix('+')?.split_once('+')?;
    Some((id.to_string(), title, w, h, ax.parse().ok()?, ay.parse().ok()?))
}

fn list_windows() -> Vec<CaptureSource> {
    let Ok(out) = Command::new("xwininfo").args(["-root", "-tree"]).output() else {
        return Vec::new();
    };
    let text = String::from_utf8_lossy(&out.stdout);
    let mut wins: Vec<CaptureSource> = Vec::new();
    for line in text.lines() {
        let Some((id, title, w, h, x, y)) = parse_tree_line(line) else {
            continue;
        };
        // skip unnamed helpers, tiny widgets, and our own windows
        if w < 200 || h < 120 || title.is_empty() || title == "onetake" || title == "onetake camera"
        {
            continue;
        }
        // frame + client both appear with the same title: keep the larger
        // (the frame, i.e. the window as the user sees it)
        if let Some(existing) = wins.iter_mut().find(|s| s.label == title) {
            if (w * h) > (existing.width * existing.height) {
                existing.id = id;
                existing.width = w;
                existing.height = h;
                existing.x = x;
                existing.y = y;
            }
            continue;
        }
        wins.push(CaptureSource {
            kind: "window".into(),
            id,
            label: title,
            width: w,
            height: h,
            x,
            y,
            primary: false,
        });
    }
    wins
}

/// Fresh geometry for a window right before recording starts (it may have
/// moved since the picker was populated).
fn window_geometry(id: &str) -> Result<(u32, u32, i32, i32), String> {
    let out = Command::new("xwininfo")
        .args(["-id", id])
        .output()
        .map_err(|e| e.to_string())?;
    let text = String::from_utf8_lossy(&out.stdout);
    let field = |key: &str| -> Option<i64> {
        text.lines()
            .find(|l| l.trim_start().starts_with(key))?
            .rsplit(':')
            .next()?
            .trim()
            .parse()
            .ok()
    };
    let x = field("Absolute upper-left X").ok_or("window vanished")?;
    let y = field("Absolute upper-left Y").ok_or("window vanished")?;
    let w = field("Width").ok_or("window vanished")?;
    let h = field("Height").ok_or("window vanished")?;
    Ok((w as u32, h as u32, x as i32, y as i32))
}

#[tauri::command]
pub fn list_capture_sources() -> Result<Vec<CaptureSource>, String> {
    let mut sources: Vec<CaptureSource> = list_screens()?
        .into_iter()
        .map(|s| {
            let kind_label = if s.name.starts_with("eDP") {
                "Built-in display"
            } else {
                "External display"
            };
            CaptureSource {
                kind: "screen".into(),
                id: s.name.clone(),
                label: format!("{kind_label} ({}) {}x{}", s.name, s.width, s.height),
                width: s.width,
                height: s.height,
                x: s.x,
                y: s.y,
                primary: s.primary,
            }
        })
        .collect();
    sources.extend(list_windows());
    Ok(sources)
}

#[derive(Serialize, Clone)]
pub struct Webcam {
    pub path: String,
    pub name: String,
}

#[tauri::command]
pub fn list_webcams() -> Vec<Webcam> {
    let mut devs: Vec<Webcam> = std::fs::read_dir("/dev")
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|e| {
            let file = e.file_name().to_string_lossy().to_string();
            if !file.starts_with("video") {
                return None;
            }
            let name = std::fs::read_to_string(format!("/sys/class/video4linux/{file}/name"))
                .map(|n| n.trim().to_string())
                .unwrap_or_else(|_| "Camera".into());
            Some(Webcam {
                path: format!("/dev/{file}"),
                name,
            })
        })
        .collect();
    devs.sort_by(|a, b| a.path.cmp(&b.path));
    devs
}

fn spawn_bubble(dev: &str, screen: &CaptureSource) -> Option<Child> {
    Command::new("ffplay")
        .args([
            "-f",
            "video4linux2",
            "-i",
            dev,
            "-x",
            &BUBBLE_W.to_string(),
            "-y",
            &BUBBLE_H.to_string(),
            "-left",
            &(screen.x + screen.width as i32 - BUBBLE_W - 32).to_string(),
            "-top",
            &(screen.y + screen.height as i32 - BUBBLE_H - 96).to_string(),
            "-noborder",
            "-alwaysontop",
            "-window_title",
            "onetake camera",
            "-loglevel",
            "quiet",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok()
}

/// Resolve a "screen:NAME" / "window:0x..." capture id into a region.
fn resolve_capture(capture: Option<&str>) -> Result<CaptureSource, String> {
    if let Some(id) = capture.and_then(|c| c.strip_prefix("window:")) {
        let (w, h, x, y) = window_geometry(id)?;
        return Ok(CaptureSource {
            kind: "window".into(),
            id: id.into(),
            label: String::new(),
            width: w,
            height: h,
            x,
            y,
            primary: false,
        });
    }
    let screens = list_screens()?;
    let name = capture.and_then(|c| c.strip_prefix("screen:"));
    let s = screens
        .iter()
        .find(|s| Some(s.name.as_str()) == name)
        .or_else(|| screens.iter().find(|s| s.primary))
        .unwrap_or(&screens[0]);
    Ok(CaptureSource {
        kind: "screen".into(),
        id: s.name.clone(),
        label: String::new(),
        width: s.width,
        height: s.height,
        x: s.x,
        y: s.y,
        primary: s.primary,
    })
}

#[tauri::command(async)]
pub fn start_recording(
    app: tauri::AppHandle,
    state: tauri::State<RecorderState>,
    capture: Option<String>,
    webcam: Option<String>,
    mic: bool,
) -> Result<String, String> {
    let mut guard = state.0.lock().map_err(|_| "recorder lock poisoned")?;
    if guard.is_some() {
        return Err("a recording is already in progress".into());
    }

    let mut target = resolve_capture(capture.as_deref())?;
    // x264 with yuv420p requires even dimensions; windows are often odd-sized
    target.width &= !1;
    target.height &= !1;

    let dir = pipeline_dir().join("samples");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let ts = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs();
    let out = dir.join(format!("recording_{ts}.mp4"));

    // self-view first, so the capture includes it from frame one
    let bubble = webcam.as_deref().and_then(|dev| spawn_bubble(dev, &target));

    let mut cmd = Command::new("ffmpeg");
    cmd.arg("-y").args([
        "-thread_queue_size",
        "1024",
        "-video_size",
        &format!("{}x{}", target.width, target.height),
        "-framerate",
        "30",
        "-f",
        "x11grab",
        "-i",
        &format!("{}.0+{},{}", display(), target.x, target.y),
    ]);
    if mic {
        cmd.args(["-thread_queue_size", "1024", "-f", "pulse", "-i", "default"]);
    }
    cmd.args(["-map", "0:v"]);
    if mic {
        cmd.args(["-map", "1:a", "-c:a", "aac", "-b:a", "192k"]);
    }
    cmd.args([
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]);
    cmd.arg(&out);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null());

    let ffmpeg = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => {
            if let Some(mut b) = bubble {
                let _ = b.kill();
            }
            return Err(format!("failed to start ffmpeg: {e}"));
        }
    };

    // get the app out of the shot; the floating controls window takes over
    if let Some(main) = app.get_webview_window("main") {
        let _ = main.hide();
    }
    let _ = tauri::WebviewWindowBuilder::new(
        &app,
        "controls",
        tauri::WebviewUrl::App("index.html#controls".into()),
    )
    .title("onetake")
    .inner_size(232.0, 56.0)
    .position((target.x + 24) as f64, (target.y + target.height as i32 - 56 - 24) as f64)
    .decorations(false)
    .always_on_top(true)
    .resizable(false)
    .skip_taskbar(true)
    .build();

    let out_str = out.to_string_lossy().to_string();
    *guard = Some(RecordingHandle {
        ffmpeg,
        bubble,
        output: out,
    });
    Ok(out_str)
}

#[tauri::command(async)]
pub fn stop_recording(
    app: tauri::AppHandle,
    state: tauri::State<RecorderState>,
) -> Result<String, String> {
    let mut guard = state.0.lock().map_err(|_| "recorder lock poisoned")?;
    let Some(mut handle) = guard.take() else {
        return Err("no recording in progress".into());
    };

    if let Some(mut b) = handle.bubble.take() {
        let _ = b.kill();
        let _ = b.wait();
    }

    // 'q' asks ffmpeg to finalize the moov atom cleanly; a hard kill would
    // leave an unplayable mp4
    if let Some(stdin) = handle.ffmpeg.stdin.as_mut() {
        let _ = stdin.write_all(b"q");
    }
    let start = std::time::Instant::now();
    loop {
        if matches!(handle.ffmpeg.try_wait(), Ok(Some(_))) {
            break;
        }
        if start.elapsed() > std::time::Duration::from_secs(10) {
            let _ = handle.ffmpeg.kill();
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }

    if let Some(controls) = app.get_webview_window("controls") {
        let _ = controls.close();
    }
    if let Some(main) = app.get_webview_window("main") {
        let _ = main.show();
        let _ = main.set_focus();
    }

    let path = handle.output.to_string_lossy().to_string();
    let _ = app.emit("recording-done", serde_json::json!({ "path": path }));
    Ok(path)
}
