#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
pub mod commands;
pub mod models;
pub mod services;
use tauri::Manager;
use tauri_plugin_dialog::DialogExt;

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            match services::backend::start(app) {
                Ok(backend) => {
                    app.manage(backend);
                }
                Err(error) => {
                    let handle = app.handle().clone();
                    app.dialog()
                        .message(error)
                        .title("BillFlow could not start")
                        .kind(tauri_plugin_dialog::MessageDialogKind::Error)
                        .show(move |_| handle.exit(1));
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::app::app_info,
            commands::backend::get_backend_connection,
            commands::export::save_export_bytes,
            commands::print::print_file,
            commands::app::open_customer_display,
        ])
        .build(tauri::generate_context!())
        .expect("Could not start BillFlow; see the application-data backend.log")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(backend) = app.try_state::<services::backend::Backend>() {
                    backend.stop();
                }
            }
        });
}
