use serde_json::Value;
use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::Emitter;

mod recorder;
use recorder::{
    list_capture_sources, list_webcams, start_recording, stop_recording, RecorderState,
};

/// Where the Python pipeline lives. Override with ONETAKE_PIPELINE.
pub(crate) fn pipeline_dir() -> PathBuf {
    std::env::var("ONETAKE_PIPELINE")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            dirs::home_dir()
                .expect("no home dir")
                .join("Source/onetake")
        })
}

/// Spawn `uv run onetake <args>`, forward its NDJSON stdout lines to the
/// frontend as "pipeline" events (tagged with the source path so the UI can
/// track many jobs at once), and return the final "done" payload.
fn run_pipeline(app: &tauri::AppHandle, source: &str, args: Vec<String>) -> Result<Value, String> {
    let mut child = Command::new("uv")
        .arg("run")
        .arg("--project")
        .arg(pipeline_dir())
        .arg("onetake")
        .args(&args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("failed to spawn uv (is it on PATH?): {e}"))?;

    // drain stderr on a thread so a chatty pipeline can't deadlock the pipe
    let stderr = child.stderr.take().expect("stderr piped");
    let err_thread = std::thread::spawn(move || {
        let mut buf = String::new();
        let _ = BufReader::new(stderr).read_to_string(&mut buf);
        buf
    });

    let stdout = child.stdout.take().expect("stdout piped");
    let mut done: Option<Value> = None;
    for line in BufReader::new(stdout).lines() {
        let line = line.map_err(|e| e.to_string())?;
        let Ok(mut v) = serde_json::from_str::<Value>(&line) else {
            continue;
        };
        if let Value::Object(ref mut map) = v {
            map.insert("path".into(), Value::String(source.to_string()));
        }
        let _ = app.emit("pipeline", &v);
        match v.get("event").and_then(|e| e.as_str()) {
            Some("done") => done = Some(v.clone()),
            Some("error") => {
                let msg = v
                    .get("message")
                    .and_then(|m| m.as_str())
                    .unwrap_or("pipeline error")
                    .to_string();
                let _ = child.wait();
                return Err(msg);
            }
            _ => {}
        }
    }

    let status = child.wait().map_err(|e| e.to_string())?;
    let stderr_text = err_thread.join().unwrap_or_default();
    if !status.success() {
        let tail: String = stderr_text
            .lines()
            .rev()
            .take(15)
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
            .collect::<Vec<_>>()
            .join("\n");
        return Err(if tail.is_empty() {
            "pipeline exited abnormally".into()
        } else {
            tail
        });
    }
    done.ok_or_else(|| "pipeline finished without a result".to_string())
}

/// Analyze a recording: transcribe + detect. Returns the EDL JSON.
#[tauri::command(async)]
fn analyze(app: tauri::AppHandle, path: String) -> Result<String, String> {
    let done = run_pipeline(
        &app,
        &path,
        vec![
            "process".into(),
            path.clone(),
            "--dry-run".into(),
            "--json".into(),
        ],
    )?;
    let edl_path = done
        .get("edl")
        .and_then(|e| e.as_str())
        .ok_or("no EDL path in pipeline result")?;
    std::fs::read_to_string(edl_path).map_err(|e| e.to_string())
}

/// Render from a (GUI-edited) EDL. Returns the "done" payload with paths/durations.
#[tauri::command(async)]
fn apply_edl(
    app: tauri::AppHandle,
    path: String,
    edl_json: String,
    captions: bool,
    pause_style: String,
) -> Result<Value, String> {
    let tmp = std::env::temp_dir().join(format!("onetake_gui_{}.edl.json", std::process::id()));
    std::fs::write(&tmp, edl_json).map_err(|e| e.to_string())?;
    let out = PathBuf::from(&path)
        .with_extension("edited.mp4")
        .to_string_lossy()
        .to_string();

    let mut args = vec![
        "apply".into(),
        path.clone(),
        tmp.to_string_lossy().to_string(),
        "-o".into(),
        out,
        "--pause-style".into(),
        pause_style,
        "--json".into(),
    ];
    if captions {
        args.push("--captions".into());
    }
    let result = run_pipeline(&app, &path, args);
    let _ = std::fs::remove_file(&tmp);
    result
}

#[derive(serde::Serialize)]
struct RecordingInfo {
    path: String,
    name: String,
    modified: u64,
    duration: f64,
    thumb: Option<String>,
    has_edl: bool,
    edited: Option<String>,
}

fn ffprobe_duration(p: &std::path::Path) -> f64 {
    Command::new("ffprobe")
        .args(["-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0"])
        .arg(p)
        .output()
        .ok()
        .and_then(|o| String::from_utf8_lossy(&o.stdout).trim().parse().ok())
        .unwrap_or(0.0)
}

/// The library: every recording in samples/, newest first, with a cached
/// thumbnail and processing artifacts noted.
#[tauri::command(async)]
fn list_recordings() -> Result<Vec<RecordingInfo>, String> {
    let dir = pipeline_dir().join("samples");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let thumbs = dir.join(".thumbs");
    let _ = std::fs::create_dir_all(&thumbs);

    let mut out = Vec::new();
    for entry in std::fs::read_dir(&dir).map_err(|e| e.to_string())?.flatten() {
        let path = entry.path();
        let name = path
            .file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .to_string();
        let is_video = matches!(
            path.extension().and_then(|e| e.to_str()),
            Some("mp4" | "mkv" | "webm" | "mov")
        );
        if !is_video || name.ends_with(".edited.mp4") {
            continue;
        }
        let stem = path
            .file_stem()
            .unwrap_or_default()
            .to_string_lossy()
            .to_string();
        let duration = ffprobe_duration(&path);
        let thumb = thumbs.join(format!("{stem}.jpg"));
        if !thumb.exists() {
            let _ = Command::new("ffmpeg")
                .args(["-y", "-v", "quiet", "-ss", &format!("{:.2}", duration * 0.25), "-i"])
                .arg(&path)
                .args(["-frames:v", "1", "-vf", "scale=480:-2"])
                .arg(&thumb)
                .status();
        }
        let edited = dir.join(format!("{stem}.edited.mp4"));
        let modified = entry
            .metadata()
            .ok()
            .and_then(|m| m.modified().ok())
            .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
            .map(|d| d.as_secs())
            .unwrap_or(0);
        out.push(RecordingInfo {
            path: path.to_string_lossy().to_string(),
            name,
            modified,
            duration,
            thumb: thumb
                .exists()
                .then(|| thumb.to_string_lossy().to_string()),
            has_edl: dir.join(format!("{stem}.edl.json")).exists(),
            edited: edited
                .exists()
                .then(|| edited.to_string_lossy().to_string()),
        });
    }
    out.sort_by(|a, b| b.modified.cmp(&a.modified));
    Ok(out)
}

/// EDL JSON for a recording if it was already analyzed, else None.
#[tauri::command]
fn load_edl(path: String) -> Result<Option<String>, String> {
    let p = PathBuf::from(&path).with_extension("edl.json");
    if p.exists() {
        Ok(Some(std::fs::read_to_string(p).map_err(|e| e.to_string())?))
    } else {
        Ok(None)
    }
}

/// Copy an external video into the library so all flows share one code path.
#[tauri::command(async)]
fn import_recording(path: String) -> Result<String, String> {
    let src = PathBuf::from(&path);
    let dir = pipeline_dir().join("samples");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let dest = dir.join(src.file_name().ok_or("path has no file name")?);
    if dest != src {
        std::fs::copy(&src, &dest).map_err(|e| e.to_string())?;
    }
    Ok(dest.to_string_lossy().to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(RecorderState(std::sync::Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![
            analyze,
            apply_edl,
            list_recordings,
            load_edl,
            import_recording,
            list_capture_sources,
            list_webcams,
            start_recording,
            stop_recording
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
