use std::path::PathBuf;

use tauri_plugin_dialog::DialogExt;

use crate::services::backend::Backend;

/// `save_export_bytes` — ask the user where to save an export, then write the
/// bytes. A cancelled dialog is reported as the exact string `Cancelled`.
#[tauri::command]
pub async fn save_export_bytes(
    app: tauri::AppHandle,
    state: tauri::State<'_, Backend>,
    name: String,
    bytes: Vec<u8>,
) -> Result<String, String> {
    let chosen = app
        .dialog()
        .file()
        .set_file_name(&name)
        .blocking_save_file()
        .ok_or_else(|| "Cancelled".to_string())?;

    let path: PathBuf = chosen.into_path().map_err(|e| e.to_string())?;
    let resolved = if path.exists() {
        path.canonicalize()
    } else {
        path.parent()
            .ok_or("Missing export directory")?
            .canonicalize()
            .map(|parent| parent.join(path.file_name().unwrap_or_default()))
    }
    .map_err(|e| e.to_string())?;
    if resolved.starts_with(state.data_dir.canonicalize().map_err(|e| e.to_string())?) {
        return Err("Save exports outside the application-data directory".into());
    }
    use std::io::Write;
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_nanos();
    let temporary = path.with_file_name(format!(".billflow-export-{stamp}.tmp"));
    let result = (|| -> std::io::Result<()> {
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut file = options.open(&temporary)?;
        file.write_all(&bytes)?;
        file.sync_all()?;
        std::fs::rename(&temporary, &path)
    })();
    if let Err(error) = result {
        let _ = std::fs::remove_file(&temporary);
        return Err(format!("Could not save file: {error}"));
    }
    state
        .exports
        .lock()
        .map_err(|e| e.to_string())?
        .push(path.clone());
    Ok(path.to_string_lossy().into_owned())
}
