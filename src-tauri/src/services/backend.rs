//! Own the local API process; closing its stdin requests graceful shutdown.
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
};
use tauri::Manager;

#[derive(Clone, Deserialize, Serialize)]
pub struct Connection {
    pub url: String,
    pub token: String,
}

pub struct Backend {
    pub connection: Connection,
    pub data_dir: PathBuf,
    pub child: Mutex<Child>,
    pub exports: Mutex<Vec<PathBuf>>,
}

pub fn data_dir() -> Result<PathBuf, String> {
    if cfg!(windows) {
        std::env::var_os("APPDATA").map(|p| PathBuf::from(p).join("BillFlow"))
    } else {
        std::env::var_os("XDG_DATA_HOME")
            .map(|p| PathBuf::from(p).join("billflow"))
            .or_else(|| {
                std::env::var_os("HOME").map(|p| PathBuf::from(p).join(".local/share/billflow"))
            })
    }
    .ok_or_else(|| "Cannot locate the operating system application-data directory".into())
}

pub fn start(app: &tauri::App) -> Result<Backend, String> {
    let data_dir = data_dir()?;
    fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;
    let mut command;
    if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../backend");
        let python = std::env::var_os("BILLFLOW_PYTHON")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                root.join(if cfg!(windows) {
                    ".venv/Scripts/python.exe"
                } else {
                    ".venv/bin/python"
                })
            });
        command = Command::new(python);
        command.arg(root.join("desktop_entry.py"));
    } else {
        let executable = app
            .path()
            .resource_dir()
            .map_err(|e| e.to_string())?
            .join("backend")
            .join(if cfg!(windows) {
                "billflow-api.exe"
            } else {
                "billflow-api"
            });
        command = Command::new(executable);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    let log = fs::File::create(data_dir.join("backend.log")).map_err(|e| e.to_string())?;
    let mut child = command
        .args(["--data-dir"])
        .arg(&data_dir)
        .current_dir(&data_dir)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(log)
        .spawn()
        .map_err(|e| format!("Could not start local backend: {e}"))?;
    let stdout = child.stdout.take().ok_or("Missing backend startup pipe")?;
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut line = String::new();
        let result = BufReader::new(stdout).read_line(&mut line).map(|_| line);
        let _ = tx.send(result);
    });
    let connection = rx
        .recv_timeout(std::time::Duration::from_secs(60))
        .map_err(|_| "Local API startup timed out".to_string())
        .and_then(|r| r.map_err(|e| e.to_string()))
        .and_then(|line| {
            serde_json::from_str::<Connection>(&line).map_err(|_| {
                "Local API startup failed; see backend.log in the application-data directory"
                    .to_string()
            })
        });
    match connection {
        Ok(connection) => Ok(Backend {
            connection,
            data_dir,
            child: Mutex::new(child),
            exports: Mutex::new(Vec::new()),
        }),
        Err(error) => {
            let _ = child.kill();
            let _ = child.wait();
            Err(error)
        }
    }
}

impl Backend {
    pub fn stop(&self) {
        if let Ok(mut child) = self.child.lock() {
            drop(child.stdin.take());
            for _ in 0..50 {
                if matches!(child.try_wait(), Ok(Some(_))) {
                    return;
                }
                std::thread::sleep(std::time::Duration::from_millis(100));
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}
impl Drop for Backend {
    fn drop(&mut self) {
        self.stop();
    }
}
