//! `snowman-vision`: Passive Win32 game window locator, reusable-buffer GDI `BitBlt` screen
//! capture, pure-Rust 60/60-verified 5x6 Snowman Lottery CV pipeline, and monotonic state tracker.
//!
//! Strictly passive read-only desktop window geometry and screen capture (zero process handles, zero memory inspection, zero hooks, zero input injection).

pub mod capture;
pub mod cell_classifier;
pub mod grid_detector;
pub mod image_ops;
pub mod state_tracker;
pub mod window_finder;

pub use capture::ScreenCapture;
pub use cell_classifier::{CellClassifier, CellDebugInfo};
pub use grid_detector::{compute_cell_rects, GridDetector, LotteryEvidence};
pub use image_ops::{bgr_to_hsv_opencv, BgrImage, HsvImage};
pub use snowman_core::{GridCalibration, DEFAULT_GAP_RATIO};
pub use state_tracker::{StateTracker, TrackerUpdate};
pub use window_finder::{
    compute_relative_grid_offset, translate_grid_calibration, GameWindowInfo, RealWin32Api,
    Win32WindowApi, WindowFinder, DEFAULT_TITLE_KEYWORDS, NON_GAME_SUBSTRINGS,
    OWN_WINDOW_SUBSTRINGS, VALID_WINDOW_MODES,
};
