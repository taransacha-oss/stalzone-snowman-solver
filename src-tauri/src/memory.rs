//! Current-process memory telemetry (strictly uses `GetCurrentProcess` on self only).

use std::mem::size_of;

use serde::{Deserialize, Serialize};
use windows_sys::Win32::System::ProcessStatus::{
    K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
};
use windows_sys::Win32::System::Threading::GetCurrentProcess;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MemoryStats {
    pub working_set_bytes: u64,
    pub working_set_mb: f64,
    pub private_bytes: u64,
    pub private_mb: f64,
    pub main_window_loaded: bool,
    pub map_window_loaded: bool,
    pub ultra_light_tray: bool,
}

/// Query current process working-set & pagefile usage safely without opening any external process.
pub fn query_current_process_memory(
    main_window_loaded: bool,
    map_window_loaded: bool,
    ultra_light_tray: bool,
) -> MemoryStats {
    unsafe {
        let mut pmc: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
        pmc.cb = size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        let ok = K32GetProcessMemoryInfo(
            GetCurrentProcess(),
            &mut pmc,
            size_of::<PROCESS_MEMORY_COUNTERS>() as u32,
        ) != 0;

        let (ws, priv_b) = if ok {
            (pmc.WorkingSetSize as u64, pmc.PagefileUsage as u64)
        } else {
            (0, 0)
        };

        MemoryStats {
            working_set_bytes: ws,
            working_set_mb: ((ws as f64) / (1024.0 * 1024.0) * 10.0).round() / 10.0,
            private_bytes: priv_b,
            private_mb: ((priv_b as f64) / (1024.0 * 1024.0) * 10.0).round() / 10.0,
            main_window_loaded,
            map_window_loaded,
            ultra_light_tray,
        }
    }
}
