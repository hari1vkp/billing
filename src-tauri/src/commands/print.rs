use std::process::Command;

/// `print_file` — hand a generated file to the OS print subsystem.
#[tauri::command]
pub async fn print_file(
    state: tauri::State<'_, crate::services::backend::Backend>,
    path: String,
) -> Result<(), String> {
    let file = std::path::PathBuf::from(&path);
    if !state
        .exports
        .lock()
        .map_err(|e| e.to_string())?
        .contains(&file)
        || file.extension().and_then(|s| s.to_str()) != Some("pdf")
        || !file.is_file()
    {
        return Err("Select and save a generated PDF before printing".into());
    }
    #[cfg(target_os = "windows")]
    {
        // Single-quote escaping for PowerShell string literals.
        let script = format!(
            "Start-Process -Verb Print -FilePath '{}'",
            path.replace('\'', "''")
        );
        let status = Command::new("powershell")
            .args(["-NoProfile", "-Command", &script])
            .status()
            .map_err(|e| format!("Could not start PowerShell: {e}"))?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("Print command failed with status {status}"))
        }
    }

    #[cfg(target_os = "linux")]
    {
        let status = Command::new("lp").arg("--").arg(&path).status();
        match status {
            Ok(status) if status.success() => Ok(()),
            Ok(status) => Err(format!("Print command failed with status {status}")),
            Err(e) => Err(format!("Could not open file for printing: {e}")),
        }
    }

    #[cfg(not(any(target_os = "linux", target_os = "windows")))]
    {
        let _ = path;
        Err("Printing is not supported on this platform".into())
    }
}
