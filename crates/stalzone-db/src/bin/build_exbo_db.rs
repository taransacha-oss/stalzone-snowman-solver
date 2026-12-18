use reqwest::blocking::Client;
use stalzone_db::{
    compile_from_tar_gz, fetch_latest_commit_sha, write_snapshot, DatabaseStore, EXBO_TARBALL_URL,
};
use std::env;
use std::fs::File;
use std::io::BufReader;
use std::path::PathBuf;
use std::time::{Duration, Instant};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut out_path = PathBuf::from("data/exbo_db.zst");
    let mut from_tarball: Option<PathBuf> = None;
    let mut zstd_level: i32 = 19;

    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--out" | "-o" => {
                if let Some(p) = args.next() {
                    out_path = PathBuf::from(p);
                }
            }
            "--from-tarball" | "-t" => {
                if let Some(p) = args.next() {
                    from_tarball = Some(PathBuf::from(p));
                }
            }
            "--level" | "-l" => {
                if let Some(v) = args.next() {
                    zstd_level = v.parse().unwrap_or(19);
                }
            }
            _ => {}
        }
    }

    let t0 = Instant::now();
    let commit_sha = fetch_latest_commit_sha().unwrap_or_else(|_| "unknown".to_string());
    println!("Latest EXBO-Studio/stalzone-database commit: {commit_sha}");

    let db = if let Some(tar_path) = from_tarball {
        println!("Compiling from local tarball: {}", tar_path.display());
        let file = File::open(&tar_path)?;
        compile_from_tar_gz(BufReader::new(file), commit_sha)?
    } else {
        println!("Downloading official EXBO tarball: {EXBO_TARBALL_URL}");
        let client = Client::builder()
            .user_agent("StalzoneMaster-Builder/2.0.0")
            .timeout(Duration::from_secs(180))
            .build()?;
        let resp = client.get(EXBO_TARBALL_URL).send()?.error_for_status()?;
        compile_from_tar_gz(resp, commit_sha)?
    };

    let bytes = write_snapshot(&db, &out_path, zstd_level)?;
    let compile_ms = t0.elapsed().as_millis();

    let t_load = Instant::now();
    let loaded = DatabaseStore::load_from_file(&out_path)?;
    let load_ms = t_load.elapsed().as_secs_f64() * 1000.0;

    let m = loaded.meta();
    println!("Built snapshot: {}", out_path.display());
    println!("  File size: {:.2} MiB ({bytes} bytes)", bytes as f64 / (1024.0 * 1024.0));
    println!("  Compile time: {compile_ms} ms | Load + Index time: {load_ms:.2} ms");
    println!(
        "  Items: {} (weapons={}, armor={}, artefacts={}, containers={}, attachments={}, bullets={})",
        m.item_count,
        m.weapon_count,
        m.armor_count,
        m.artefact_count,
        m.container_count,
        m.attachment_count,
        m.bullet_count
    );
    println!(
        "  Barter: {} settlements, {} recipes | Hideout: {} recipes",
        m.barter_settlement_count, m.barter_recipe_count, m.hideout_recipe_count
    );

    Ok(())
}
