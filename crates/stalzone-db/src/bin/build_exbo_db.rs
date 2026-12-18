//! Builds the bundled item databases: `exbo_db_ru.zst` and `exbo_db_global.zst`.
//!
//! `build_exbo_db [--out-dir data] [--from-tarball db.tar.gz] [--level 19]`

use stalzone_db::{
    compile_from_tar_gz, download_databases, fetch_latest_commit_sha, write_snapshot,
};
use std::env;
use std::fs::File;
use std::io::BufReader;
use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut out_dir = PathBuf::from("data");
    let mut tarball: Option<PathBuf> = None;
    let mut level = 19;

    let mut args = env::args().skip(1);
    while let (Some(name), Some(value)) = (args.next(), args.next()) {
        match name.as_str() {
            "--out-dir" => out_dir = value.into(),
            "--from-tarball" => tarball = Some(value.into()),
            "--level" => level = value.parse()?,
            _ => return Err(format!("unknown option {name}").into()),
        }
    }

    let databases = match tarball {
        Some(path) => {
            let sha = fetch_latest_commit_sha().unwrap_or_else(|_| "unknown".into());
            compile_from_tar_gz(BufReader::new(File::open(path)?), sha)?
        }
        None => download_databases()?,
    };

    for db in databases {
        let path = out_dir.join(db.meta.realm.file_name());
        let bytes = write_snapshot(&db, &path, level)?;
        let m = &db.meta;
        println!(
            "{}: {} KB, {} items, {} weapons, {} armor, {} artifacts, {} barter deals, {} crafts",
            path.display(),
            bytes / 1024,
            m.item_count,
            m.weapon_count,
            m.armor_count,
            m.artefact_count,
            m.barter_recipe_count,
            m.hideout_recipe_count
        );
    }
    Ok(())
}
