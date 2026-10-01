//! Tauri 셸. **sidecar 프로세스 관리와 네이티브 파일 다이얼로그만 한다.**
//!
//! 그래프도 학습도 모른다 — 그건 webview(프론트)와 sidecar(python)의 일이다.
//! 셸이 그래프를 알기 시작하면 브라우저로 띄우는 길이 조용히 죽는다.

use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::Duration;

use tauri::Manager;
use tauri_plugin_dialog::DialogExt;

/// sidecar가 듣는 자리. `backend/server.py`와 `frontend/src/run/runStore.ts`에도 박혀 있다.
const SIDECAR: &str = "127.0.0.1:8765";

/// 띄워둔 sidecar. **Drop되면 stdin 파이프가 닫히고 sidecar가 따라 죽는다.**
/// 그래서 앱이 사는 동안 상태로 들고 있는다. 꺼낼 일은 없다.
struct Sidecar(#[allow(dead_code)] Child);

fn port_open() -> bool {
    let addr: SocketAddr = SIDECAR.parse().expect("상수라 파싱이 실패할 수 없다");
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

fn backend_dir() -> PathBuf {
    // ponytail: 빌드 시점의 소스 경로다. 인스톨러를 만들 때 리소스 경로로 바뀐다 (아직 안 만든다).
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../backend")
}

/// sidecar를 띄운다. **이미 떠 있으면 안 띄운다** — `uvicorn --reload`를 손으로 띄워두고
/// 고치는 워크플로가 안 깨져야 하고, 앱을 두 번 띄워도 런이 두 개가 되면 안 된다.
fn spawn_sidecar() -> Option<Sidecar> {
    if port_open() {
        log::info!("sidecar가 이미 {SIDECAR}에 떠 있다. 그대로 쓴다.");
        return None;
    }
    // PyInstaller로 묶지 않는다. torch+CUDA는 3GB다 — uv가 환경을 들고 있는다.
    // stdin을 파이프로 주는 게 핵심이다: 이 프로세스가 죽으면 파이프가 닫히고 sidecar가
    // EOF를 보고 나간다(학습 중이면 끝나고 나간다). `backend/server.py:die_with_parent`.
    match Command::new("uv")
        .args(["run", "python", "server.py", "--die-with-parent"])
        .current_dir(backend_dir())
        .stdin(Stdio::piped())
        .spawn()
    {
        Ok(child) => {
            log::info!("sidecar 띄움 (pid {})", child.id());
            Some(Sidecar(child))
        }
        Err(e) => {
            // 앱은 계속 띄운다. 프론트가 "sidecar에 못 붙었다"를 이미 말해준다.
            log::error!("sidecar를 못 띄웠다: {e}. uv가 PATH에 있나?");
            None
        }
    }
}

// ── 파일 ──────────────────────────────────────────────────────────────
// fs 플러그인을 안 쓴다. 사용자가 고른 경로를 scope에 넣는 설정이 std::fs 두 줄보다 비싸다.
// 다이얼로그도 Rust에서 띄우므로 JS 쪽 권한(capabilities)도 필요 없다.

#[derive(serde::Serialize)]
struct GraphFile {
    path: String,
    text: String,
}

#[tauri::command]
fn read_graph(path: String) -> Result<String, String> {
    std::fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))
}

#[tauri::command]
fn open_graph(app: tauri::AppHandle) -> Result<Option<GraphFile>, String> {
    let Some(file) = app
        .dialog()
        .file()
        .add_filter("그래프 JSON", &["json"])
        .blocking_pick_file()
    else {
        return Ok(None); // 취소는 오류가 아니다
    };
    let path = file.into_path().map_err(|e| e.to_string())?;
    let text = std::fs::read_to_string(&path).map_err(|e| e.to_string())?;
    Ok(Some(GraphFile {
        path: path.to_string_lossy().into_owned(),
        text,
    }))
}

#[tauri::command]
fn save_graph(app: tauri::AppHandle, text: String) -> Result<Option<String>, String> {
    // ponytail: 언제나 다이얼로그를 띄운다. "열었던 파일에 덮어쓰기"는 귀찮아지면 그때.
    let Some(file) = app
        .dialog()
        .file()
        .add_filter("그래프 JSON", &["json"])
        .set_file_name("graph.json")
        .blocking_save_file()
    else {
        return Ok(None);
    };
    let path = file.into_path().map_err(|e| e.to_string())?;
    std::fs::write(&path, text).map_err(|e| e.to_string())?;
    Ok(Some(path.to_string_lossy().into_owned()))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![open_graph, save_graph, read_graph])
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }
            if let Some(sidecar) = spawn_sidecar() {
                app.manage(sidecar);
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while building tauri application");
}
