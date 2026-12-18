use std::env;
use std::fs;
use std::path::{Path, PathBuf};

fn main() {
    tauri_build::build();

    // On x86_64-pc-windows-gnu (local MinGW-w64 builds), webview2-com-sys links dynamically
    // against WebView2Loader.dll (whereas MSVC CI builds statically link WebView2LoaderStatic.lib).
    // Locate WebView2Loader.dll in Cargo's build output tree and copy it next to the target binary
    // so local GNU executables launch seamlessly without missing-DLL errors.
    let target = env::var("TARGET").unwrap_or_default();
    if target.contains("windows-gnu") {
        copy_gnu_webview2_loader();
    }
}

fn copy_gnu_webview2_loader() {
    let Ok(out_dir) = env::var("OUT_DIR") else {
        return;
    };
    let out_path = PathBuf::from(&out_dir);
    // OUT_DIR is typically <target_dir>/<profile>/build/<crate>-<hash>/out
    let Some(build_dir) = out_path.parent().and_then(|p| p.parent()) else {
        return;
    };
    let Some(profile_dir) = build_dir.parent() else {
        return;
    };

    if let Some(dll_src) = find_webview2_loader(build_dir) {
        let dest = profile_dir.join("WebView2Loader.dll");
        let _ = fs::copy(&dll_src, &dest);
        println!("cargo:rerun-if-changed={}", dll_src.display());
    }
}

fn find_webview2_loader(build_dir: &Path) -> Option<PathBuf> {
    let entries = fs::read_dir(build_dir).ok()?;
    for entry in entries.flatten() {
        let path = entry.path();
        if !path.is_dir() {
            continue;
        }
        let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
        if !name.starts_with("webview2-com-sys-") {
            continue;
        }
        let candidates = [
            path.join("out").join("x64").join("WebView2Loader.dll"),
            path.join("out").join("WebView2Loader.dll"),
        ];
        for c in candidates {
            if c.is_file() {
                return Some(c);
            }
        }
    }
    None
}
