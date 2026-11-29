use crate::{models::AppInfo, services::backend::Backend};
#[tauri::command]
pub fn app_info(state: tauri::State<'_, Backend>) -> AppInfo {
    AppInfo {
        version: env!("CARGO_PKG_VERSION").into(),
        data_dir: state.data_dir.to_string_lossy().into_owned(),
        db_path: state
            .data_dir
            .join("desktop.sqlite3")
            .to_string_lossy()
            .into_owned(),
        platform: std::env::consts::OS.into(),
    }
}

#[tauri::command]
pub fn open_customer_display(app: tauri::AppHandle, terminal: String) -> Result<(), String> {
    if terminal.len() != 24 || !terminal.bytes().all(|c| c.is_ascii_hexdigit()) {
        return Err("Invalid display terminal".into());
    }
    let url = format!("customer-display?screen={terminal}");
    tauri::WebviewWindowBuilder::new(
        &app,
        format!("display-{terminal}"),
        tauri::WebviewUrl::App(url.into()),
    )
    .title("BillFlow Customer Display")
    .decorations(false)
    .inner_size(1000.0, 700.0)
    .build()
    .map(|_| ())
    .map_err(|e| e.to_string())
}
