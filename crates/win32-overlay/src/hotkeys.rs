//! Dedicated Win32 `RegisterHotKey` / `UnregisterHotKey` message-pump manager.
//!
//! Standard Windows desktop hotkeys only — zero low-level keyboard/mouse hooks.

use app_i18n::trf;
use std::collections::HashMap;
use std::ptr::null_mut;
use std::sync::{mpsc, Arc, Mutex};
use std::thread::{self, JoinHandle};

use serde::{Deserialize, Serialize};
use windows_sys::Win32::Foundation::{GetLastError, SetLastError, ERROR_HOTKEY_ALREADY_REGISTERED};
use windows_sys::Win32::System::Threading::GetCurrentThreadId;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    RegisterHotKey, UnregisterHotKey, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    GetMessageW, PeekMessageW, PostThreadMessageW, MSG, PM_NOREMOVE, WM_APP, WM_HOTKEY, WM_QUIT,
};

const WM_APP_HOTKEY_CMD: u32 = WM_APP + 10;

/// Diagnostic check result for a single hotkey binding.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HotkeyCheckResult {
    pub action: String,
    pub binding: String,
    pub ok: bool,
    pub error: Option<String>,
}

/// Parse strings like `"F8"`, `"Alt+M"`, `"Alt+Shift+M"`, `"Ctrl+Shift+O"` into `(modifiers, vk)`.
pub fn parse_hotkey_string(hotkey: &str) -> Option<(u32, u32)> {
    let parts: Vec<String> = hotkey
        .split('+')
        .map(|p| p.trim().to_ascii_uppercase())
        .filter(|p| !p.is_empty())
        .collect();
    if parts.is_empty() {
        return None;
    }

    let mut mods: u32 = MOD_NOREPEAT;
    let mut vk: Option<u32> = None;

    for part in parts {
        match part.as_str() {
            "CTRL" | "CONTROL" => mods |= MOD_CONTROL,
            "ALT" => mods |= MOD_ALT,
            "SHIFT" => mods |= MOD_SHIFT,
            token => {
                let code = lookup_vk(token)?;
                if vk.is_some() {
                    return None; // Reject ambiguous multi-key chords like "Ctrl+F8+F9"
                }
                vk = Some(code);
            }
        }
    }

    Some((mods, vk?))
}

fn lookup_vk(token: &str) -> Option<u32> {
    if let Some(rest) = token.strip_prefix('F') {
        if let Ok(n) = rest.parse::<u32>() {
            if (1..=24).contains(&n) {
                return Some(0x6F + n);
            }
        }
    }
    if let Some(rest) = token.strip_prefix("NUMPAD") {
        if let Ok(n) = rest.parse::<u32>() {
            if n <= 9 {
                return Some(0x60 + n);
            }
        }
    }
    if token.len() == 1 {
        let b = token.as_bytes()[0];
        if b.is_ascii_uppercase() || b.is_ascii_digit() {
            return Some(b as u32);
        }
    }
    match token {
        "INSERT" | "INS" => Some(0x2D),
        "DELETE" | "DEL" => Some(0x2E),
        "HOME" => Some(0x24),
        "END" => Some(0x23),
        "PGUP" | "PAGEUP" => Some(0x21),
        "PGDN" | "PAGEDOWN" => Some(0x22),
        "SPACE" => Some(0x20),
        "PAUSE" => Some(0x13),
        "TAB" => Some(0x09),
        _ => None,
    }
}

/// Probe candidate hotkey bindings on the calling thread by calling `RegisterHotKey` + immediate
/// `UnregisterHotKey`. For live app diagnostics while `WinHotkeyManager` is already running,
/// prefer `WinHotkeyManager::diagnostics()`.
pub fn check_hotkey_conflicts(bindings: &HashMap<String, String>) -> Vec<HotkeyCheckResult> {
    let mut actions: Vec<&String> = bindings.keys().collect();
    actions.sort();

    let mut seen: HashMap<(u32, u32), String> = HashMap::new();
    let mut results = Vec::with_capacity(actions.len());
    let mut probe_id: i32 = 9001;

    for action in actions {
        let binding = bindings[action].clone();
        let Some((mods, vk)) = parse_hotkey_string(&binding) else {
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding: binding.clone(),
                ok: false,
                error: Some(trf!("{}: такого сочетания нет", "{}: no such combination", "{}: такого сполучення немає", binding)),
            });
            continue;
        };

        if seen.contains_key(&(mods, vk)) {
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding: binding.clone(),
                ok: false,
                error: Some(trf!("{}: уже занята другим действием", "{}: already used by another action", "{}: вже зайнята іншою дією", binding)),
            });
            continue;
        }

        let id = probe_id;
        probe_id += 1;
        let (ok, err_code) = unsafe {
            SetLastError(0);
            let res = RegisterHotKey(null_mut(), id, mods, vk) != 0;
            let err = GetLastError();
            if res {
                UnregisterHotKey(null_mut(), id);
            }
            (res, err)
        };

        if ok {
            seen.insert((mods, vk), action.clone());
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding,
                ok: true,
                error: None,
            });
        } else {
            let msg = if err_code == ERROR_HOTKEY_ALREADY_REGISTERED {
                trf!("{}: занята другой программой", "{}: taken by another program", "{}: зайнята іншою програмою", binding)
            } else {
                trf!("{}: Windows отказала, ошибка {}", "{}: Windows refused, error {}", "{}: Windows відмовила, помилка {}", binding, err_code)
            };
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding,
                ok: false,
                error: Some(msg),
            });
        }
    }

    results
}

enum HotkeyCommand {
    RegisterAll {
        bindings: HashMap<String, String>,
        reply: mpsc::Sender<Vec<HotkeyCheckResult>>,
    },
    UnregisterAll {
        reply: mpsc::Sender<()>,
    },
}

/// Dedicated Win32 message-pump thread for global hotkeys (`RegisterHotKey`).
pub struct WinHotkeyManager {
    thread_id: u32,
    cmd_tx: mpsc::Sender<HotkeyCommand>,
    last_results: Arc<Mutex<Vec<HotkeyCheckResult>>>,
    join_handle: Option<JoinHandle<()>>,
}

impl WinHotkeyManager {
    /// Start the dedicated hotkey thread. `on_press` is invoked whenever a registered hotkey fires.
    pub fn start<F>(on_press: F) -> Self
    where
        F: Fn(&str) + Send + Sync + 'static,
    {
        let on_press: Arc<dyn Fn(&str) + Send + Sync> = Arc::new(on_press);
        let (cmd_tx, cmd_rx) = mpsc::channel::<HotkeyCommand>();
        let (ready_tx, ready_rx) = mpsc::channel::<u32>();
        let last_results = Arc::new(Mutex::new(Vec::<HotkeyCheckResult>::new()));
        let last_results_bg = Arc::clone(&last_results);

        let join_handle = thread::Builder::new()
            .name("stalzone-hotkeys".to_string())
            .spawn(move || {
                unsafe {
                    // Force creation of this thread's Win32 message queue before reporting thread_id.
                    let mut msg: MSG = std::mem::zeroed();
                    PeekMessageW(&mut msg, null_mut(), 0, 0, PM_NOREMOVE);
                    let tid = GetCurrentThreadId();
                    let _ = ready_tx.send(tid);

                    let mut id_to_action: HashMap<i32, String> = HashMap::new();

                    loop {
                        let status = GetMessageW(&mut msg, null_mut(), 0, 0);
                        if status <= 0 {
                            break;
                        }
                        match msg.message {
                            WM_HOTKEY => {
                                let hk_id = msg.wParam as i32;
                                if let Some(action) = id_to_action.get(&hk_id) {
                                    on_press(action);
                                }
                            }
                            WM_APP_HOTKEY_CMD => {
                                while let Ok(cmd) = cmd_rx.try_recv() {
                                    match cmd {
                                        HotkeyCommand::RegisterAll { bindings, reply } => {
                                            unregister_map(&mut id_to_action);
                                            let mut next_id: i32 = 1001;
                                            let results = register_map(
                                                &bindings,
                                                &mut id_to_action,
                                                &mut next_id,
                                            );
                                            if let Ok(mut guard) = last_results_bg.lock() {
                                                *guard = results.clone();
                                            }
                                            let _ = reply.send(results);
                                        }
                                        HotkeyCommand::UnregisterAll { reply } => {
                                            unregister_map(&mut id_to_action);
                                            if let Ok(mut guard) = last_results_bg.lock() {
                                                guard.clear();
                                            }
                                            let _ = reply.send(());
                                        }
                                    }
                                }
                            }
                            _ => {}
                        }
                    }

                    unregister_map(&mut id_to_action);
                }
            })
            .expect("failed to spawn hotkey thread");

        let thread_id = ready_rx.recv().unwrap_or(0);

        Self {
            thread_id,
            cmd_tx,
            last_results,
            join_handle: Some(join_handle),
        }
    }

    /// Replace all currently registered global hotkeys with `bindings`.
    pub fn register_all(&self, bindings: HashMap<String, String>) -> Vec<HotkeyCheckResult> {
        let (reply_tx, reply_rx) = mpsc::channel();
        if self
            .cmd_tx
            .send(HotkeyCommand::RegisterAll {
                bindings,
                reply: reply_tx,
            })
            .is_err()
        {
            return Vec::new();
        }
        unsafe {
            PostThreadMessageW(self.thread_id, WM_APP_HOTKEY_CMD, 0, 0);
        }
        reply_rx.recv().unwrap_or_default()
    }

    /// Unregister all active hotkeys.
    pub fn unregister_all(&self) {
        let (reply_tx, reply_rx) = mpsc::channel();
        if self
            .cmd_tx
            .send(HotkeyCommand::UnregisterAll { reply: reply_tx })
            .is_ok()
        {
            unsafe {
                PostThreadMessageW(self.thread_id, WM_APP_HOTKEY_CMD, 0, 0);
            }
            let _ = reply_rx.recv();
        }
    }

    /// Return the most recent registration/conflict diagnostics snapshot.
    pub fn diagnostics(&self) -> Vec<HotkeyCheckResult> {
        self.last_results
            .lock()
            .map(|g| g.clone())
            .unwrap_or_default()
    }

    /// Cleanly stop the hotkey message loop and unregister all bindings.
    pub fn shutdown(&mut self) {
        if let Some(handle) = self.join_handle.take() {
            unsafe {
                PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0);
            }
            let _ = handle.join();
        }
    }
}

impl Drop for WinHotkeyManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

unsafe fn unregister_map(id_to_action: &mut HashMap<i32, String>) {
    for &hk_id in id_to_action.keys() {
        UnregisterHotKey(null_mut(), hk_id);
    }
    id_to_action.clear();
}

unsafe fn register_map(
    bindings: &HashMap<String, String>,
    id_to_action: &mut HashMap<i32, String>,
    next_id: &mut i32,
) -> Vec<HotkeyCheckResult> {
    let mut actions: Vec<&String> = bindings.keys().collect();
    actions.sort();

    let mut seen: HashMap<(u32, u32), String> = HashMap::new();
    let mut results = Vec::with_capacity(actions.len());

    for action in actions {
        let binding = bindings[action].clone();
        let Some((mods, vk)) = parse_hotkey_string(&binding) else {
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding: binding.clone(),
                ok: false,
                error: Some(trf!("{}: такого сочетания нет", "{}: no such combination", "{}: такого сполучення немає", binding)),
            });
            continue;
        };

        if seen.contains_key(&(mods, vk)) {
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding: binding.clone(),
                ok: false,
                error: Some(trf!("{}: уже занята другим действием", "{}: already used by another action", "{}: вже зайнята іншою дією", binding)),
            });
            continue;
        }

        let hk_id = *next_id;
        *next_id += 1;

        SetLastError(0);
        let ok = RegisterHotKey(null_mut(), hk_id, mods, vk) != 0;
        if ok {
            id_to_action.insert(hk_id, action.clone());
            seen.insert((mods, vk), action.clone());
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding,
                ok: true,
                error: None,
            });
        } else {
            let err_code = GetLastError();
            let msg = if err_code == ERROR_HOTKEY_ALREADY_REGISTERED {
                trf!("{}: занята другой программой", "{}: taken by another program", "{}: зайнята іншою програмою", binding)
            } else {
                trf!("{}: Windows отказала, ошибка {}", "{}: Windows refused, error {}", "{}: Windows відмовила, помилка {}", binding, err_code)
            };
            results.push(HotkeyCheckResult {
                action: action.clone(),
                binding,
                ok: false,
                error: Some(msg),
            });
        }
    }

    results
}
