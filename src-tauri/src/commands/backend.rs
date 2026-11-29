use crate::services::backend::{Backend, Connection};
#[tauri::command]
pub fn get_backend_connection(state: tauri::State<'_, Backend>) -> Connection {
    state.connection.clone()
}
