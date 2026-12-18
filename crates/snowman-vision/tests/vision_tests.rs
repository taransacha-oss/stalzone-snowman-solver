use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;

use snowman_core::{BoardState, CellObservation, GridCalibration, Rarity, SnowmanSolver};
use snowman_vision::{
    compute_cell_rects, compute_relative_grid_offset, translate_grid_calibration, BgrImage,
    CellClassifier, CellDebugInfo, GridDetector, LotteryEvidence, ScreenCapture, StateTracker, Win32WindowApi,
    WindowFinder, VALID_WINDOW_MODES,
};

const GT_TURBOVIK: [[&str; 6]; 5] = [
    [".", "G/R", ".", ".", ".", "."],
    ["Y/R", "R/Y", "R/Y", "Y/R", "R/Y", "."],
    [".", "G/R", ".", ".", "R/R", "."],
    [".", "G/G", ".", "G/G", "G/Y", "Y/Y"],
    [".", ".", ".", ".", "G/Y", "."],
];

const GT_SNOWMAN_FULL: [[&str; 6]; 5] = [
    ["G/Y", "G/Y", "G/Y", "G/G", "G/G", "G/G"],
    ["Y/Y", "Y/Y", "Y/Y", "G/Y", "G/G", "G/R"],
    ["G/Y", "G/Y", "R/Y", "R/R", "G/R", "R/G"],
    ["G/G", "G/R", "R/Y", "G/R", "G/G", "G/R"],
    ["G/G", "G/Y", "Y/R", "G/Y", "G/R", "R/G"],
];

fn screenshots_dir() -> Option<PathBuf> {
    let val = std::env::var("STALZONE_TEST_SCREENSHOTS_DIR").ok()?;
    let trimmed = val.trim();
    if trimmed.is_empty() {
        return None;
    }
    let p = PathBuf::from(trimmed);
    if p.is_dir() {
        Some(p)
    } else {
        None
    }
}

fn load_bgr(path: &PathBuf) -> BgrImage {
    let img = image::open(path)
        .unwrap_or_else(|e| panic!("Failed to load image {}: {e}", path.display()))
        .to_rgb8();
    let (w, h) = img.dimensions();
    BgrImage::from_rgb(w as usize, h as usize, img.as_raw()).unwrap()
}

fn obs_to_code(obs: CellObservation) -> String {
    if !obs.opened {
        return ".".to_string();
    }
    let bg = match obs.bg {
        Rarity::Yellow => 'Y',
        Rarity::Red => 'R',
        Rarity::Gray => 'G',
        Rarity::Unknown => 'U',
    };
    let bd = match obs.border {
        Rarity::Yellow => 'Y',
        Rarity::Red => 'R',
        Rarity::Gray => 'G',
        Rarity::Unknown => 'U',
    };
    format!("{bg}/{bd}")
}

fn apply_gamma(img: &BgrImage, g: f64) -> BgrImage {
    let mut lut = [0u8; 256];
    for (i, slot) in lut.iter_mut().enumerate() {
        let v = ((i as f64) / 255.0).powf(1.0 / g) * 255.0;
        *slot = v.round().clamp(0.0, 255.0) as u8;
    }
    let data = img.data.iter().map(|&b| lut[b as usize]).collect();
    BgrImage {
        width: img.width,
        height: img.height,
        data,
    }
}

fn apply_brightness(img: &BgrImage, delta: i32) -> BgrImage {
    let data = img
        .data
        .iter()
        .map(|&b| (b as i32 + delta).clamp(0, 255) as u8)
        .collect();
    BgrImage {
        width: img.width,
        height: img.height,
        data,
    }
}

fn apply_mult(img: &BgrImage, mult: f32) -> BgrImage {
    let data = img
        .data
        .iter()
        .map(|&b| ((b as f32) * mult).round().clamp(0.0, 255.0) as u8)
        .collect();
    BgrImage {
        width: img.width,
        height: img.height,
        data,
    }
}

fn apply_contrast(img: &BgrImage, alpha: f32) -> BgrImage {
    let data = img
        .data
        .iter()
        .map(|&b| (((b as f32) - 128.0) * alpha + 128.0).round().clamp(0.0, 255.0) as u8)
        .collect();
    BgrImage {
        width: img.width,
        height: img.height,
        data,
    }
}

fn apply_channel_scale(img: &BgrImage, sb: f32, sg: f32, sr: f32) -> BgrImage {
    let mut data = img.data.clone();
    for px in data.chunks_exact_mut(3) {
        px[0] = ((px[0] as f32) * sb).round().clamp(0.0, 255.0) as u8;
        px[1] = ((px[1] as f32) * sg).round().clamp(0.0, 255.0) as u8;
        px[2] = ((px[2] as f32) * sr).round().clamp(0.0, 255.0) as u8;
    }
    BgrImage {
        width: img.width,
        height: img.height,
        data,
    }
}

fn draw_rect_filled(img: &mut BgrImage, x0: i32, y0: i32, x1: i32, y1: i32, bgr: [u8; 3]) {
    let ix0 = x0.max(0) as usize;
    let iy0 = y0.max(0) as usize;
    let ix1 = (x1.min(img.width as i32)).max(0) as usize;
    let iy1 = (y1.min(img.height as i32)).max(0) as usize;
    for y in iy0..iy1 {
        for x in ix0..ix1 {
            img.set_pixel(x, y, bgr);
        }
    }
}

fn draw_rect_outline(
    img: &mut BgrImage,
    x0: i32,
    y0: i32,
    x1: i32,
    y1: i32,
    bgr: [u8; 3],
    thickness: i32,
) {
    draw_rect_filled(img, x0, y0, x1, y0 + thickness, bgr);
    draw_rect_filled(img, x0, y1 - thickness, x1, y1, bgr);
    draw_rect_filled(img, x0, y0, x0 + thickness, y1, bgr);
    draw_rect_filled(img, x1 - thickness, y0, x1, y1, bgr);
}

fn render_synthetic_lottery_board(
    canvas_w: usize,
    canvas_h: usize,
    grid_x: i32,
    grid_y: i32,
    pitch: i32,
) -> (BgrImage, GridCalibration, [[&'static str; 6]; 5]) {
    let mut canvas = BgrImage::filled(canvas_w, canvas_h, [38, 30, 24]);
    let gap = ((pitch as f64) * 0.097).round() as i32;
    let cell_sz = pitch - gap;
    let gt = [
        [".", "G/R", ".", "G/Y", "Y/Y", "."],
        ["Y/R", "R/Y", "G/G", "R/R", ".", "G/R"],
        [".", "G/G", "R/G", ".", "G/Y", "."],
        ["G/Y", ".", "Y/R", "G/R", "R/Y", "G/G"],
        [".", "G/G", ".", "G/Y", "Y/Y", "."],
    ];
    let bezel_blue = [188u8, 104, 74];

    for (r, row) in gt.iter().enumerate() {
        for (c, &code) in row.iter().enumerate() {
            let x0 = grid_x + (c as i32) * pitch;
            let y0 = grid_y + (r as i32) * pitch;
            let x1 = x0 + cell_sz;
            let y1 = y0 + cell_sz;
            let bg_bgr = match code.as_bytes()[0] {
                b'.' => [92u8, 46, 36],
                b'G' => [64, 61, 60],
                b'R' => [48, 42, 86],
                b'Y' => [36, 76, 102],
                _ => [64, 61, 60],
            };
            draw_rect_filled(&mut canvas, x0, y0, x1, y1, bg_bgr);
            // Subtle bottom glow
            for dy in (cell_sz / 2)..cell_sz {
                let frac = ((dy - cell_sz / 2) as f32) / ((cell_sz / 2).max(1) as f32);
                let col = [
                    ((bg_bgr[0] as f32) + frac * 18.0).clamp(0.0, 255.0) as u8,
                    ((bg_bgr[1] as f32) + frac * 18.0).clamp(0.0, 255.0) as u8,
                    ((bg_bgr[2] as f32) + frac * 18.0).clamp(0.0, 255.0) as u8,
                ];
                draw_rect_filled(&mut canvas, x0 + 2, y0 + dy, x1 - 1, y0 + dy + 1, col);
            }
            if code == "." {
                draw_rect_outline(&mut canvas, x0, y0, x1, y1, bezel_blue, 2);
            } else {
                let bcol = match code.as_bytes()[2] {
                    b'Y' => [48u8, 172, 232],
                    b'R' => [88, 76, 215],
                    _ => [182, 178, 174],
                };
                let dash = 10;
                let mut px = x0;
                while px < x1 {
                    let xe = (px + dash).min(x1);
                    draw_rect_filled(&mut canvas, px, y0, xe, y0 + 2, bcol);
                    draw_rect_filled(&mut canvas, px, y1 - 2, xe, y1, bcol);
                    px += dash * 2;
                }
                let mut py = y0;
                while py < y1 {
                    let ye = (py + dash).min(y1);
                    draw_rect_filled(&mut canvas, x0, py, x0 + 2, ye, bcol);
                    draw_rect_filled(&mut canvas, x1 - 2, py, x1, ye, bcol);
                    py += dash * 2;
                }
            }
        }
    }

    let cal = GridCalibration::with_gaps(
        grid_x,
        grid_y,
        5 * pitch + cell_sz,
        4 * pitch + cell_sz,
        (gap as f64) / (pitch as f64),
        (gap as f64) / (pitch as f64),
    );
    (canvas, cal, gt)
}

#[test]
fn test_real_screenshots_60_of_60_and_filters_and_zero_fp() {
    let Some(dir) = screenshots_dir() else {
        println!("STALZONE_TEST_SCREENSHOTS_DIR not set; skipping real-screenshot assertions (CI mode)");
        return;
    };

    let clf = CellClassifier::new();
    let det = GridDetector::new(clf);
    let solver = SnowmanSolver::new(None, false);

    // 1. Turbovik midgame screenshot (30/30 + mode + solver exact forced move)
    let img_turb = load_bgr(&dir.join("media_1797290601746_07196899.jpg"));
    let cal_turb = det
        .detect_grid(&img_turb, (0, 0), None)
        .expect("Failed to detect grid on Turbovik screenshot");
    assert_eq!(GridDetector::detect_game_mode(&img_turb, &cal_turb), Some("turbovik"));

    let rects_turb = compute_cell_rects(&cal_turb, 0, 0);
    let (infos_turb, valid_turb) = clf.classify_board(&img_turb, &rects_turb);
    assert_eq!(valid_turb, 30, "Turbovik valid cells != 30");
    for r in 0..5 {
        for c in 0..6 {
            let got = obs_to_code(infos_turb[r * 6 + c].observation);
            assert_eq!(got, GT_TURBOVIK[r][c], "Turbovik mismatch at ({},{})", r + 1, c + 1);
        }
    }
    let board_turb =
        BoardState::from_cells(infos_turb.iter().map(|i| i.observation).collect()).unwrap();
    let res_turb = solver.solve(&board_turb, false);
    assert!(res_turb.consistent);
    assert_eq!(res_turb.num_hypotheses, 1);
    let bm = res_turb.best_move.unwrap();
    assert_eq!((bm.row, bm.col), (4, 5));
    assert!((bm.prob_yellow - 1.0).abs() < 1e-6);

    // 2. Snowman full-reveal screenshot (30/30 + 4/4 legendaries complete)
    let img_snow = load_bgr(&dir.join("media_1797290741151_4ca4b1f6.jpg"));
    let cal_snow = det
        .detect_grid(&img_snow, (0, 0), None)
        .expect("Failed to detect grid on Snowman full screenshot");
    let rects_snow = compute_cell_rects(&cal_snow, 0, 0);
    let (infos_snow, valid_snow) = clf.classify_board(&img_snow, &rects_snow);
    assert_eq!(valid_snow, 30, "Snowman full valid cells != 30");
    for r in 0..5 {
        for c in 0..6 {
            let got = obs_to_code(infos_snow[r * 6 + c].observation);
            assert_eq!(
                got,
                GT_SNOWMAN_FULL[r][c],
                "Snowman full mismatch at ({},{})",
                r + 1,
                c + 1
            );
        }
    }
    let board_snow =
        BoardState::from_cells(infos_snow.iter().map(|i| i.observation).collect()).unwrap();
    let res_snow = solver.solve(&board_snow, false);
    assert!(res_snow.consistent);
    assert_eq!(res_snow.found_legendaries, 4);
    assert!(res_snow.best_move.is_none());

    // 3. Negative non-lottery screens (Rules + Tooltip) -> 0 false positives!
    for neg_name in [
        "media_1797290558244_d6054e8d.jpg",
        "media_1797290760640_5cca7b1b.jpg",
    ] {
        let neg_img = load_bgr(&dir.join(neg_name));
        assert!(
            det.detect_grid(&neg_img, (0, 0), None).is_none(),
            "False positive grid detected on {neg_name}"
        );
    }

    // 4. Calibration ±3px drift tolerance on Snowman full
    for (dx, dy) in [(3, -2), (-3, 3)] {
        let shifted = GridCalibration::with_gaps(
            cal_snow.x + dx,
            cal_snow.y + dy,
            cal_snow.w,
            cal_snow.h,
            cal_snow.gap_x_ratio,
            cal_snow.gap_y_ratio,
        );
        let (infos, valid) = clf.classify_board(&img_snow, &compute_cell_rects(&shifted, 0, 0));
        assert_eq!(valid, 30);
        for r in 0..5 {
            for c in 0..6 {
                assert_eq!(
                    obs_to_code(infos[r * 6 + c].observation),
                    GT_SNOWMAN_FULL[r][c],
                    "Drift ({dx},{dy}) mismatch at ({},{})",
                    r + 1,
                    c + 1
                );
            }
        }
    }

    // 5. ±20% gamma, brightness, mult, contrast, Night Light, Freestyle cool -> 60/60 exact!
    for (name, img, rects, gt) in [
        ("turbovik", &img_turb, &rects_turb, &GT_TURBOVIK),
        ("snowman", &img_snow, &rects_snow, &GT_SNOWMAN_FULL),
    ] {
        let variants = [
            ("gamma=0.75", apply_gamma(img, 0.75)),
            ("gamma=1.25", apply_gamma(img, 1.25)),
            ("mult=0.80", apply_mult(img, 0.80)),
            ("mult=1.20", apply_mult(img, 1.20)),
            ("bright=-25", apply_brightness(img, -25)),
            ("bright=+30", apply_brightness(img, 30)),
            ("contrast=0.80", apply_contrast(img, 0.80)),
            ("contrast=1.20", apply_contrast(img, 1.20)),
            ("night_light_30", apply_channel_scale(img, 0.78, 0.93, 1.0)),
            ("freestyle_cool", apply_channel_scale(img, 1.08, 1.0, 0.88)),
        ];
        for (label, v_img) in &variants {
            let (infos, valid) = clf.classify_board(v_img, rects);
            assert_eq!(valid, 30, "{name} {label} valid={valid}");
            for r in 0..5 {
                for c in 0..6 {
                    assert_eq!(
                        obs_to_code(infos[r * 6 + c].observation),
                        gt[r][c],
                        "{name} {label} mismatch at ({},{})",
                        r + 1,
                        c + 1
                    );
                }
            }
        }
    }

    // 6. Hover highlight + partial slate-gray tooltip occlusion
    let targets = [(0usize, "."), (6, "Y/R"), (7, "R/Y"), (1, "G/R")];
    let mut hovered = img_turb.clone();
    for &(idx, _) in &targets {
        let (x0, y0, x1, y1) = rects_turb[idx];
        for y in (y0.max(0) as usize)..(y1.min(hovered.height as i32) as usize) {
            for x in (x0.max(0) as usize)..(x1.min(hovered.width as i32) as usize) {
                let p = hovered.pixel(x, y);
                hovered.set_pixel(
                    x,
                    y,
                    [
                        ((p[0] as f32) * 0.82 + 255.0 * 0.18).clamp(0.0, 255.0) as u8,
                        ((p[1] as f32) * 0.82 + 255.0 * 0.18).clamp(0.0, 255.0) as u8,
                        ((p[2] as f32) * 0.82 + 255.0 * 0.18).clamp(0.0, 255.0) as u8,
                    ],
                );
            }
        }
    }
    let (h_infos, _) = clf.classify_board(&hovered, &rects_turb);
    for &(idx, expected) in &targets {
        assert!(h_infos[idx].valid_lottery_cell);
        assert_eq!(obs_to_code(h_infos[idx].observation), expected);
    }

    // Partial tooltip occlusion rejected
    for idx in [0usize, 6, 7] {
        let (x0, y0, x1, y1) = rects_turb[idx];
        let mut occ = img_turb.clone();
        draw_rect_filled(&mut occ, x0, y0, x0 + ((x1 - x0) as f32 * 0.45) as i32, y1, [65, 58, 52]);
        let hsv = occ.to_hsv();
        let inf = clf.classify_cell(&hsv, x0, y0, x1, y1);
        assert!(inf.observation.occluded, "idx={idx} should be occluded");
        assert!(!inf.valid_lottery_cell, "idx={idx} should be invalid");
    }

    // 7. Swapped tab highlights -> detects "snowman"
    let mut swapped = img_turb.clone();
    let mid_x = cal_turb.x + cal_turb.w / 2;
    let half_span = ((cal_turb.w as f64) * 0.28) as i32;
    let ty0 = (cal_turb.y - ((cal_turb.h as f64) * 0.16) as i32).max(0) as usize;
    let ty1 = (cal_turb.y - ((cal_turb.h as f64) * 0.08) as i32).max(0) as usize;
    let lx0 = (mid_x - half_span).max(0) as usize;
    let lx1 = (mid_x - 4).max(0) as usize;
    let rx0 = (mid_x + 4).max(0) as usize;
    let rx1 = (mid_x + half_span).min(img_turb.width as i32) as usize;
    let swap_w = (lx1 - lx0).min(rx1 - rx0);
    for y in ty0..ty1 {
        for dx in 0..swap_w {
            let lp = img_turb.pixel(lx0 + dx, y);
            let rp = img_turb.pixel(rx0 + dx, y);
            swapped.set_pixel(lx0 + dx, y, rp);
            swapped.set_pixel(rx0 + dx, y, lp);
        }
    }
    assert_eq!(GridDetector::detect_game_mode(&swapped, &cal_turb), Some("snowman"));
}

#[test]
fn test_synthetic_board_roi_filters_and_gray_table_zero_fp() {
    let clf = CellClassifier::new();
    let det = GridDetector::new(clf);

    let (mut canvas, expected_cal, gt) = render_synthetic_lottery_board(1440, 900, 420, 160, 100);
    // Add distracting bright HUD boxes outside game ROI
    let mut y = 20;
    while y < 860 {
        draw_rect_outline(&mut canvas, 10, y, 300, y + 26, [210, 210, 210], 2);
        y += 40;
    }

    // 1. ROI detection with secondary-monitor screen_offset
    let screen_off = (1920, 100);
    let roi_screen = (1920 + 360, 100 + 110, 760, 620);
    let cal_roi = det
        .detect_grid(&canvas, screen_off, Some(roi_screen))
        .expect("Synthetic ROI detection failed");
    assert!((cal_roi.x - (expected_cal.x + screen_off.0)).abs() <= 4);
    assert!((cal_roi.y - (expected_cal.y + screen_off.1)).abs() <= 4);
    assert!((cal_roi.w - expected_cal.w).abs() <= 6);
    assert!((cal_roi.h - expected_cal.h).abs() <= 6);

    let cal_local = GridCalibration::with_gaps(
        cal_roi.x - screen_off.0,
        cal_roi.y - screen_off.1,
        cal_roi.w,
        cal_roi.h,
        cal_roi.gap_x_ratio,
        cal_roi.gap_y_ratio,
    );
    let rects = compute_cell_rects(&cal_local, 0, 0);
    let (infos, valid) = clf.classify_board(&canvas, &rects);
    assert_eq!(valid, 30);
    for r in 0..5 {
        for c in 0..6 {
            assert_eq!(obs_to_code(infos[r * 6 + c].observation), gt[r][c]);
        }
    }

    // 2. ROI missing board or too small returns None
    assert!(det.detect_grid(&canvas, (0, 0), Some((0, 0, 320, 800))).is_none());
    assert!(det.detect_grid(&canvas, (0, 0), Some((400, 150, 100, 100))).is_none());

    // 3. Full-screen detection
    let cal_full = det.detect_grid(&canvas, (0, 0), None).unwrap();
    assert!((cal_full.x - expected_cal.x).abs() <= 4);
    assert!((cal_full.y - expected_cal.y).abs() <= 4);

    // 4. Filter robustness on synthetic board -> 30/30
    let filter_imgs = [
        ("gamma=0.80", apply_gamma(&canvas, 0.80)),
        ("gamma=1.20", apply_gamma(&canvas, 1.20)),
        ("bright=-20", apply_brightness(&canvas, -20)),
        ("bright=+20", apply_brightness(&canvas, 20)),
        ("contrast=0.80", apply_contrast(&canvas, 0.80)),
        ("contrast=1.20", apply_contrast(&canvas, 1.20)),
        ("night_light", apply_channel_scale(&canvas, 0.78, 0.93, 1.0)),
        ("freestyle_cool", apply_channel_scale(&canvas, 1.08, 1.0, 0.88)),
    ];
    for (label, vimg) in &filter_imgs {
        let (finfos, fvalid) = clf.classify_board(vimg, &rects);
        assert_eq!(fvalid, 30, "Synthetic {label} valid={fvalid}");
        for r in 0..5 {
            for c in 0..6 {
                assert_eq!(
                    obs_to_code(finfos[r * 6 + c].observation),
                    gt[r][c],
                    "Synthetic {label} mismatch at ({},{})",
                    r + 1,
                    c + 1
                );
            }
        }
    }

    // 5. Synthetic 5x6 gray/white inventory grid must NOT false-positive
    let mut fake_inv = BgrImage::filled(1000, 800, [65, 65, 65]);
    for r in 0..5 {
        for c in 0..6 {
            let x0 = 150 + c * 110;
            let y0 = 100 + r * 110;
            draw_rect_outline(&mut fake_inv, x0, y0, x0 + 98, y0 + 98, [190, 190, 190], 2);
        }
    }
    assert!(det.detect_grid(&fake_inv, (0, 0), None).is_none());
    assert!(det.detect_grid(&BgrImage::filled(100, 100, [0, 0, 0]), (0, 0), None).is_none());
    assert!(det.detect_grid(&BgrImage::filled(800, 600, [50, 50, 50]), (0, 0), None).is_none());
}

struct MockWindow {
    hwnd: isize,
    title: String,
    visible: bool,
    minimized: bool,
    client_rect: (i32, i32, i32, i32),
    window_rect: (i32, i32, i32, i32),
    style: u32,
    ex_style: u32,
}

struct FakeWin32 {
    windows: HashMap<isize, MockWindow>,
    order: Vec<isize>,
    monitor: (i32, i32, i32, i32),
}

impl FakeWin32 {
    fn new(list: Vec<MockWindow>) -> Self {
        let mut order = Vec::with_capacity(list.len());
        let mut windows = HashMap::new();
        for w in list {
            order.push(w.hwnd);
            windows.insert(w.hwnd, w);
        }
        Self {
            windows,
            order,
            monitor: (0, 0, 1920, 1080),
        }
    }
}

impl Win32WindowApi for FakeWin32 {
    fn enum_windows(&self) -> Vec<isize> {
        self.order.clone()
    }
    fn is_window_visible(&self, hwnd: isize) -> bool {
        self.windows.get(&hwnd).is_some_and(|w| w.visible)
    }
    fn is_iconic(&self, hwnd: isize) -> bool {
        self.windows.get(&hwnd).is_some_and(|w| w.minimized)
    }
    fn get_window_title(&self, hwnd: isize) -> String {
        self.windows.get(&hwnd).map_or_else(String::new, |w| w.title.clone())
    }
    fn get_client_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32) {
        self.windows.get(&hwnd).map_or((0, 0, 0, 0), |w| w.client_rect)
    }
    fn get_window_rect_screen(&self, hwnd: isize) -> (i32, i32, i32, i32) {
        self.windows.get(&hwnd).map_or((0, 0, 0, 0), |w| w.window_rect)
    }
    fn get_window_style(&self, hwnd: isize) -> u32 {
        self.windows.get(&hwnd).map_or(0, |w| w.style)
    }
    fn get_window_ex_style(&self, hwnd: isize) -> u32 {
        self.windows.get(&hwnd).map_or(0, |w| w.ex_style)
    }
    fn get_monitor_rect(&self, _hwnd: isize) -> (i32, i32, i32, i32) {
        self.monitor
    }
}

#[test]
fn test_window_finder_filtering_modes_translation_and_live_smoke() {
    const WS_CAPTION: u32 = 0x00C0_0000;
    const WS_THICKFRAME: u32 = 0x0004_0000;
    const WS_POPUP: u32 = 0x8000_0000;
    const WS_EX_TOPMOST: u32 = 0x0000_0008;

    let fake = FakeWin32::new(vec![
        MockWindow {
            hwnd: 100,
            title: "Stalzone Master v2.0.0 — Tactical PDA".into(),
            visible: true,
            minimized: false,
            client_rect: (100, 100, 1280, 760),
            window_rect: (100, 100, 1280, 760),
            style: WS_CAPTION,
            ex_style: 0,
        },
        MockWindow {
            hwnd: 101,
            title: "Stalzone Snowman Solver v1.1.0".into(),
            visible: true,
            minimized: false,
            client_rect: (100, 100, 1100, 760),
            window_rect: (100, 100, 1100, 760),
            style: WS_CAPTION,
            ex_style: 0,
        },
        MockWindow {
            hwnd: 102,
            title: "Карта Зоны — STALZONE".into(),
            visible: true,
            minimized: false,
            client_rect: (200, 100, 900, 700),
            window_rect: (200, 100, 900, 700),
            style: WS_POPUP,
            ex_style: 0,
        },
        MockWindow {
            hwnd: 103,
            title: "STALZONE Wiki — Google Chrome".into(),
            visible: true,
            minimized: false,
            client_rect: (0, 0, 1920, 1040),
            window_rect: (0, 0, 1920, 1040),
            style: WS_CAPTION,
            ex_style: 0,
        },
        MockWindow {
            hwnd: 104,
            title: "STALZONE".into(),
            visible: true,
            minimized: false,
            client_rect: (0, 0, 1920, 1080),
            window_rect: (0, 0, 1920, 1080),
            style: WS_POPUP,
            ex_style: 0,
        },
    ]);

    let wf = WindowFinder::with_api(fake);
    let info = wf.find_game_window().expect("Should find STALZONE window");
    assert_eq!(info.hwnd, 104);
    assert_eq!(info.title, "STALZONE");
    assert_eq!(info.window_mode, "borderless");
    assert!(info.has_valid_client_area());

    // Fullscreen suspect
    let fake_fs = FakeWin32::new(vec![MockWindow {
        hwnd: 201,
        title: "STALCRAFT: X".into(),
        visible: true,
        minimized: false,
        client_rect: (0, 0, 1920, 1080),
        window_rect: (0, 0, 1920, 1080),
        style: WS_POPUP,
        ex_style: WS_EX_TOPMOST,
    }]);
    let info_fs = WindowFinder::with_api(fake_fs).find_game_window().unwrap();
    assert_eq!(info_fs.window_mode, "fullscreen_suspect");

    // Minimized window
    let fake_min = FakeWin32::new(vec![MockWindow {
        hwnd: 302,
        title: "STALZONE".into(),
        visible: true,
        minimized: true,
        client_rect: (120, 80, 1280, 720),
        window_rect: (120, 80, 1280, 720),
        style: WS_CAPTION | WS_THICKFRAME,
        ex_style: 0,
    }]);
    let info_min = WindowFinder::with_api(fake_min).find_game_window().unwrap();
    assert!(info_min.is_minimized);
    assert_eq!(info_min.client_rect, (0, 0, 0, 0));
    assert!(!info_min.has_valid_client_area());

    // Relative offset + move + resize translation
    let cal = GridCalibration::new(440, 180, 720, 580);
    let c1 = (120, 80, 1280, 720);
    assert!(WindowFinder::<snowman_vision::RealWin32Api>::is_calibration_in_client(&cal, c1, 16));
    let rel = compute_relative_grid_offset(&cal, c1);
    assert_eq!(rel, (320, 100));

    let moved = translate_grid_calibration(&cal, rel, (400, 200, 1280, 720), None);
    assert_eq!((moved.x, moved.y, moved.w, moved.h), (720, 300, 720, 580));

    let scaled = translate_grid_calibration(&cal, rel, (100, 50, 1920, 1080), Some((1280, 720)));
    assert_eq!((scaled.x, scaled.y, scaled.w, scaled.h), (580, 200, 1080, 870));

    // Real passive Win32 desktop smoke test
    let live_wf = WindowFinder::new();
    if let Some(live) = live_wf.find_game_window() {
        assert!(VALID_WINDOW_MODES.contains(&live.window_mode.as_str()));
        assert!(!live.title.to_lowercase().contains("stalzone master"));
        assert!(!live.title.to_lowercase().contains("snowman solver"));
    }
}

#[test]
fn test_screen_capture_bounds_and_gdi_speed() {
    let mut cap = ScreenCapture::new();
    let (px, py, pw, ph) = cap.primary_monitor_geometry();
    assert!(pw > 0 && ph > 0);

    // Invalid dims rejected
    assert!(cap.grab_region(0, 0, 0, 10).is_err());
    assert!(cap.grab_region(0, 0, 10, -5).is_err());

    // Completely out of bounds rejected
    let (vx, vy, vw, vh) = cap.virtual_screen_geometry();
    assert!(cap.grab_region(vx + vw + 500, vy + vh + 500, 64, 64).is_err());

    // Partially out of bounds zero-pads cleanly
    let partial = cap.grab_region(vx - 20, vy - 15, 60, 50).unwrap();
    assert_eq!((partial.width, partial.height), (60, 50));
    for y in 0..15 {
        for x in 0..60 {
            assert_eq!(partial.pixel(x, y), [0, 0, 0]);
        }
    }
    for y in 0..50 {
        for x in 0..20 {
            assert_eq!(partial.pixel(x, y), [0, 0, 0]);
        }
    }

    // Reusable-buffer ROI grab timing proof
    let _warm = cap.grab_region(px, py, 720.min(pw), 580.min(ph)).unwrap();
    let t0 = Instant::now();
    for _ in 0..10 {
        let img = cap.grab_region(px, py, 720.min(pw), 580.min(ph)).unwrap();
        assert_eq!(img.width, 720.min(pw) as usize);
    }
    let avg_roi_ms = (t0.elapsed().as_secs_f64() * 1000.0) / 10.0;
    println!("Win32 GDI BitBlt ROI (720x580) avg: {avg_roi_ms:.3} ms");
}

#[test]
fn test_state_tracker_monotonic_anti_tooltip_reset_and_full_reveal() {
    let solver = Arc::new(SnowmanSolver::new(None, false));
    let mut tracker = StateTracker::new(solver);

    let make_unopened = || CellDebugInfo {
        observation: CellObservation {
            opened: false,
            bg: Rarity::Unknown,
            border: Rarity::Unknown,
            confidence: 0.95,
            occluded: false,
        },
        bg_hsv: (118.0, 120.0, 90.0),
        border_counts: (0, 0, 0),
        border_mean_v: 130.0,
        corner_spread: 8.0,
        valid_lottery_cell: true,
    };

    let make_opened = |bg: Rarity, border: Rarity| CellDebugInfo {
        observation: CellObservation {
            opened: true,
            bg,
            border,
            confidence: 0.94,
            occluded: false,
        },
        bg_hsv: (20.0, 140.0, 120.0),
        border_counts: (50, 0, 0),
        border_mean_v: 160.0,
        corner_spread: 10.0,
        valid_lottery_cell: true,
    };

    // Frame 1 & 2: fresh unopened board with turbovik tab
    let base_frame = vec![make_unopened(); 30];
    let u1 = tracker.process_frame_with_mode(&base_frame, 30, Some("turbovik"));
    assert!(u1.lottery_visible);
    assert_eq!(u1.detected_game_mode, None); // debounced 2 frames
    let u2 = tracker.process_frame_with_mode(&base_frame, 30, Some("turbovik"));
    assert_eq!(u2.detected_game_mode.as_deref(), Some("turbovik"));

    // Open 3 yellows at corners 0, 5, 24 (each needs 2 frames debounce)
    let mut frame = base_frame.clone();
    frame[0] = make_opened(Rarity::Yellow, Rarity::Gray);
    frame[5] = make_opened(Rarity::Yellow, Rarity::Gray);
    frame[24] = make_opened(Rarity::Yellow, Rarity::Gray);
    let _ = tracker.process_frame(&frame, 30);
    let u_open = tracker.process_frame(&frame, 30);
    assert!(u_open.board_changed);
    assert_eq!(u_open.board.found_legendaries(), 3);

    // Anti-tooltip occlusion on cell 0 must NOT erase committed Yellow!
    let mut occ_frame = frame.clone();
    occ_frame[0] = CellDebugInfo::invalid_occluded(0.1);
    let u_occ = tracker.process_frame(&occ_frame, 29);
    assert!(u_occ.board.cells[0].opened);
    assert_eq!(u_occ.board.cells[0].bg, Rarity::Yellow);

    // 4th yellow at 29 + full 30-cell auto-reveal -> exact clicks == 4 & full_reveal_detected == true!
    let mut full_frame = vec![make_opened(Rarity::Gray, Rarity::Gray); 30];
    for &yi in &[0usize, 5, 24, 29] {
        full_frame[yi] = make_opened(Rarity::Yellow, Rarity::Gray);
    }
    // Set yellow borders on orthogonal neighbors of corners so the board is 100% logically consistent!
    for &ni in &[1usize, 6, 4, 11, 18, 25, 23, 28] {
        full_frame[ni] = make_opened(Rarity::Gray, Rarity::Yellow);
    }
    let _ = tracker.process_frame(&full_frame, 30);
    let u_fin = tracker.process_frame(&full_frame, 30);
    assert!(u_fin.board.is_complete());
    assert_eq!(u_fin.completed_card_clicks, Some(4)); // 3 prior + 1 needed, NOT 30!
    assert!(u_fin.full_reveal_detected);

    // Card reset back to unopened blue (2 frames debounce)
    let _ = tracker.process_frame(&base_frame, 30);
    let u_reset = tracker.process_frame(&base_frame, 30);
    assert!(u_reset.board_changed);
    assert_eq!(u_reset.board.opened_count(), 0);
}

/// Gray clouds crossed by bright grid lines, like the in-game world map at high zoom.
fn render_cloudy_world_map(w: usize, h: usize, line_step: usize, offset: (usize, usize)) -> BgrImage {
    let mut img = BgrImage::filled(w, h, [0, 0, 0]);
    for y in 0..h {
        for x in 0..w {
            let wave = ((x as f64) / 170.0).sin() * 14.0 + ((y as f64) / 130.0).cos() * 12.0;
            let base = (126.0 + wave) as u8;
            let on_line = (x + line_step - offset.0 % line_step) % line_step < 2
                || (y + line_step - offset.1 % line_step) % line_step < 2;
            let v = if on_line { 226 } else { base };
            img.set_pixel(x, y, [v, v, v.saturating_sub(4)]);
        }
    }
    img
}

/// Calibration saved on a 1920x1080 screen with the lottery open.
fn full_hd_calibration() -> GridCalibration {
    GridCalibration::with_gaps(593, 257, 735, 610, 0.097, 0.097)
}

#[test]
fn test_world_map_never_shows_overlay_or_changes_board() {
    let clf = CellClassifier::new();
    let cal = full_hd_calibration();
    let rects = compute_cell_rects(&cal, 0, 0);

    let map = render_cloudy_world_map(1920, 1080, 124, (593, 257));
    let (map_infos, map_valid) = clf.classify_board(&map, &rects);
    assert!(
        map_valid >= 21,
        "the frame must pass the plain cell count to reproduce the bug, valid={map_valid}"
    );
    let map_ev = LotteryEvidence::measure(&map, &cal, &map_infos);
    assert!(!map_ev.is_lottery(), "world map taken for the lottery: {map_ev:?}");

    let mut tracker = StateTracker::new(Arc::new(SnowmanSolver::new(None, false)));
    for _ in 0..12 {
        let upd = tracker.process_live_frame(&map_infos, map_valid, &map_ev);
        assert!(!upd.lottery_visible);
        assert_eq!(upd.board.opened_count(), 0);
    }

    // The real board appears on the second frame, and the map opened over it hides the overlay.
    let (board, board_cal, _) = render_synthetic_lottery_board(1440, 900, 420, 160, 100);
    let (infos, valid) = clf.classify_board(&board, &compute_cell_rects(&board_cal, 0, 0));
    let ev = LotteryEvidence::measure(&board, &board_cal, &infos);
    assert!(ev.is_lottery(), "lottery not recognised: {ev:?}");
    assert!(!tracker.process_live_frame(&infos, valid, &ev).lottery_visible);
    let mut shown = tracker.process_live_frame(&infos, valid, &ev);
    assert!(shown.lottery_visible);
    for _ in 0..3 {
        shown = tracker.process_live_frame(&infos, valid, &ev);
    }
    assert!(shown.board.opened_count() > 0);

    let _ = tracker.process_live_frame(&map_infos, map_valid, &map_ev);
    let hidden = tracker.process_live_frame(&map_infos, map_valid, &map_ev);
    assert!(!hidden.lottery_visible, "the overlay must hide after two map frames");
    assert_eq!(hidden.board, shown.board, "the map must not change the tracked board");
}

#[test]
fn test_real_lottery_screens_keep_evidence_under_filters() {
    let Some(dir) = screenshots_dir() else {
        println!("STALZONE_TEST_SCREENSHOTS_DIR not set; skipping real-screenshot assertions (CI mode)");
        return;
    };
    let clf = CellClassifier::new();
    let det = GridDetector::new(clf);
    for name in [
        "media_1797290601746_07196899.jpg",
        "media_1797290741151_4ca4b1f6.jpg",
    ] {
        let img = load_bgr(&dir.join(name));
        let cal = det.detect_grid(&img, (0, 0), None).expect("grid");
        let rects = compute_cell_rects(&cal, 0, 0);
        for (label, variant) in [
            ("plain", img.clone()),
            ("gamma=0.75", apply_gamma(&img, 0.75)),
            ("gamma=1.25", apply_gamma(&img, 1.25)),
            ("mult=0.80", apply_mult(&img, 0.80)),
            ("mult=1.20", apply_mult(&img, 1.20)),
            ("night_light_30", apply_channel_scale(&img, 0.78, 0.93, 1.0)),
            ("freestyle_cool", apply_channel_scale(&img, 1.08, 1.0, 0.88)),
        ] {
            let (infos, _) = clf.classify_board(&variant, &rects);
            let ev = LotteryEvidence::measure(&variant, &cal, &infos);
            assert!(ev.is_lottery(), "{name} {label}: {ev:?}");
        }
    }
}
