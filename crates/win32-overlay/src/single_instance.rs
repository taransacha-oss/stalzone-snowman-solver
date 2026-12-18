//! Named Win32 Mutex guard preventing duplicate instances of Stalzone Master.

use std::ptr::null;

use windows_sys::Win32::Foundation::{
    CloseHandle, GetLastError, SetLastError, ERROR_ACCESS_DENIED, ERROR_ALREADY_EXISTS, HANDLE,
};
use windows_sys::Win32::System::Threading::CreateMutexW;

use crate::win32_helpers::to_wide;

/// Default named mutex for Stalzone Master v2.0.0.
pub const DEFAULT_MUTEX_NAME: &str = "Global\\StalzoneMaster_SingleInstance";

/// RAII Win32 named mutex guard. Closes the handle cleanly on drop.
pub struct SingleInstanceGuard {
    name: String,
    handle: Option<HANDLE>,
    already_running: bool,
}

unsafe impl Send for SingleInstanceGuard {}
unsafe impl Sync for SingleInstanceGuard {}

impl SingleInstanceGuard {
    /// Attempt to acquire the default Stalzone Master single-instance mutex.
    pub fn acquire_default() -> Self {
        Self::acquire(DEFAULT_MUTEX_NAME)
    }

    /// Attempt to acquire a named Win32 mutex.
    ///
    /// If `Global\...` returns `ERROR_ACCESS_DENIED` (e.g. restricted session),
    /// transparently falls back to `Local\...`.
    pub fn acquire(name: &str) -> Self {
        let mut target_name = name.to_string();
        let (handle, err) = create_mutex_raw(&target_name);

        let (handle, err) = if handle.is_null()
            && err == ERROR_ACCESS_DENIED
            && target_name.starts_with("Global\\")
        {
            target_name = format!("Local\\{}", &target_name["Global\\".len()..]);
            create_mutex_raw(&target_name)
        } else {
            (handle, err)
        };

        if handle.is_null() {
            // Unexpected OS error: do not block app startup.
            return Self {
                name: target_name,
                handle: None,
                already_running: false,
            };
        }

        if err == ERROR_ALREADY_EXISTS {
            unsafe {
                CloseHandle(handle);
            }
            return Self {
                name: target_name,
                handle: None,
                already_running: true,
            };
        }

        Self {
            name: target_name,
            handle: Some(handle),
            already_running: false,
        }
    }

    /// Returns `true` if this process holds the primary instance lock.
    pub fn is_primary(&self) -> bool {
        !self.already_running
    }

    /// Returns `true` if another instance already owns the mutex.
    pub fn already_running(&self) -> bool {
        self.already_running
    }

    /// Returns the effective Win32 mutex name.
    pub fn name(&self) -> &str {
        &self.name
    }
}

impl Drop for SingleInstanceGuard {
    fn drop(&mut self) {
        if let Some(handle) = self.handle.take() {
            unsafe {
                CloseHandle(handle);
            }
        }
    }
}

fn create_mutex_raw(name: &str) -> (HANDLE, u32) {
    let wide = to_wide(name);
    unsafe {
        SetLastError(0);
        let handle = CreateMutexW(null(), 0, wide.as_ptr());
        let err = GetLastError();
        (handle, err)
    }
}
