//! `StalzoneSnowmanSolver.exe` compatibility shim.
//!
//! The v1.1.0 portable updater extracts the new release over the old install and then relaunches
//! the executable it was started from, `StalzoneSnowmanSolver.exe`. Without this shim that would be
//! the old Python build, so the user would stay on v1.1.0 and be offered the update again forever.
//! Old Desktop / Start Menu shortcuts point at the same file. This shim replaces it and simply
//! starts `StalzoneMaster.exe` from the same folder, forwarding any arguments.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};

const TARGET_EXE: &str = "StalzoneMaster.exe";

fn target_path(shim_exe: &Path) -> Option<PathBuf> {
    let dir = shim_exe.parent()?;
    let target = dir.join(TARGET_EXE);
    target.is_file().then_some(target)
}

fn main() -> ExitCode {
    let Ok(me) = std::env::current_exe() else {
        return ExitCode::FAILURE;
    };
    let Some(target) = target_path(&me) else {
        return ExitCode::FAILURE;
    };
    let mut cmd = Command::new(&target);
    cmd.args(std::env::args_os().skip(1));
    if let Some(dir) = target.parent() {
        cmd.current_dir(dir);
    }
    match cmd.spawn() {
        Ok(_) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_master_exe_next_to_shim() {
        let dir = std::env::temp_dir().join(format!("stalzone_shim_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let shim = dir.join("StalzoneSnowmanSolver.exe");
        assert!(target_path(&shim).is_none());
        std::fs::write(dir.join(TARGET_EXE), b"MZ").unwrap();
        assert_eq!(target_path(&shim), Some(dir.join(TARGET_EXE)));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
