//! The installed M1-Music app owns its runtime, settings, models and service namespace.
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    process::Command,
};

fn contents_at(exe: &Path) -> Option<PathBuf> {
    let macos = exe.parent()?;
    let contents = macos.parent()?;
    let app = contents.parent()?;
    (macos.file_name()? == "MacOS"
        && contents.file_name()? == "Contents"
        && app.extension()? == "app")
        .then(|| contents.to_owned())
}

pub fn contents() -> Option<PathBuf> {
    if !cfg!(target_os = "macos") {
        return None;
    }
    contents_at(&env::current_exe().ok()?)
}

pub fn installed() -> bool {
    contents().is_some()
}

pub fn bundled_python() -> Option<PathBuf> {
    contents().map(|p| p.join("Resources/m1-runtime/python/bin/python3.13"))
}

fn data_root_for(override_path: Option<PathBuf>, home: Option<PathBuf>) -> anyhow::Result<PathBuf> {
    if let Some(path) = override_path {
        anyhow::ensure!(path.is_absolute(), "M1_MUSIC_DATA_DIR must be absolute");
        anyhow::ensure!(
            !path
                .components()
                .any(|c| matches!(c, std::path::Component::ParentDir)),
            "M1_MUSIC_DATA_DIR must not contain parent traversal"
        );
        anyhow::ensure!(
            path.parent().is_some(),
            "M1_MUSIC_DATA_DIR must not be the filesystem root"
        );
        if let Some(home) = home.as_ref() {
            anyhow::ensure!(
                !home.starts_with(&path),
                "M1_MUSIC_DATA_DIR must not be the home directory or an ancestor"
            );
        }
        return Ok(path);
    }
    let home = home
        .filter(|p| p.is_absolute())
        .ok_or_else(|| anyhow::anyhow!("M1-Music requires an absolute user home directory"))?;
    Ok(home.join("Library/Application Support/M1-Music"))
}

fn configured_data_root() -> anyhow::Result<PathBuf> {
    data_root_for(
        env::var_os("M1_MUSIC_DATA_DIR").map(PathBuf::from),
        env::var_os("HOME").map(PathBuf::from),
    )
}

/// Validate before doing any I/O; invalid installation paths never fall back to
/// the upstream application's settings or panic in a background thread.
pub fn validate() -> anyhow::Result<()> {
    if installed() {
        let root = configured_data_root()?;
        if root.exists() || root.is_symlink() {
            anyhow::ensure!(
                !root.is_symlink() && root.is_dir(),
                "M1-Music data root must be a real directory"
            );
            if let (Ok(real), Some(home)) = (root.canonicalize(), env::var_os("HOME")) {
                if let Ok(home) = PathBuf::from(home).canonicalize() {
                    anyhow::ensure!(
                        !home.starts_with(real),
                        "M1-Music data root must not contain the home directory"
                    );
                }
            }
        }
    }
    Ok(())
}

/// Claim only a new or empty dedicated custom directory. Never adopt an existing
/// nonempty user directory, and never rewrite another marker. Legacy custom roots
/// remain usable but their contents cannot be automatically uninstalled.
#[cfg(unix)]
fn claim_root(root: &Path) -> anyhow::Result<()> {
    use std::os::unix::fs::MetadataExt;
    if root.is_symlink() {
        anyhow::bail!("Refusing a symbolic link as M1-Music data root");
    }
    if !root.exists() {
        fs::create_dir_all(root)?;
    }
    if fs::read_dir(root)?.next().is_some() {
        return Ok(());
    }
    let real = root.canonicalize()?;
    let meta = fs::metadata(&real)?;
    let marker = serde_json::json!({
        "product": "com.braindumplabs.m1music",
        "schema": 1,
        "root": real,
        "device": meta.dev(),
        "inode": meta.ino(),
    });
    let path = root.join(".m1-music-owner.json");
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)
    {
        Ok(mut file) => {
            file.write_all(&serde_json::to_vec_pretty(&marker)?)?;
            file.sync_all()?;
        }
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
        Err(error) => return Err(error.into()),
    }
    Ok(())
}

pub fn prepare_data_root() -> anyhow::Result<()> {
    validate()?;
    #[cfg(unix)]
    if let Some(root) = data_root() {
        // The dedicated default root has an established product namespace.
        // Custom roots require positive ownership proof for automatic removal.
        if env::var_os("M1_MUSIC_DATA_DIR").is_some() {
            claim_root(&root)?;
        }
    }
    Ok(())
}

pub fn data_root() -> Option<PathBuf> {
    contents()?;
    configured_data_root().ok()
}

pub fn instance() -> Option<String> {
    let root = data_root()?;
    Some(format!(
        "{:x}",
        Sha256::digest(root.to_string_lossy().as_bytes())
    ))
}

/// Keep worker-created caches with this application's data, without changing the user's shell.
pub fn configure_command(command: &mut Command) {
    if let Some(root) = data_root() {
        command
            .env("M1_MUSIC_DATA_DIR", &root)
            .env("XDG_CACHE_HOME", root.join("cache"))
            .env("HF_HOME", root.join("cache/huggingface"))
            .env("HF_HUB_CACHE", root.join("cache/huggingface/hub"))
            .env("TORCH_HOME", root.join("cache/torch"))
            .env("PYTHONDONTWRITEBYTECODE", "1");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn invalid_data_directories_are_reported_without_panicking() {
        assert!(data_root_for(Some(PathBuf::from("relative")), None).is_err());
        assert!(data_root_for(None, None).is_err());
        assert!(data_root_for(None, Some(PathBuf::from("relative"))).is_err());
        assert_eq!(
            data_root_for(Some(PathBuf::from("/tmp/m1-instance")), None).unwrap(),
            PathBuf::from("/tmp/m1-instance")
        );
    }

    #[cfg(unix)]
    #[test]
    fn claims_only_empty_custom_roots() {
        let fixture = std::env::temp_dir().join(format!("m1-owner-{}", uuid::Uuid::new_v4()));
        let new_root = fixture.join("new");
        let legacy = fixture.join("legacy");
        fs::create_dir_all(&legacy).unwrap();
        fs::write(legacy.join("personal.txt"), "preserved").unwrap();
        claim_root(&new_root).unwrap();
        claim_root(&legacy).unwrap();
        let marker = new_root.join(".m1-music-owner.json");
        let initial = fs::read(&marker).unwrap();
        claim_root(&new_root).unwrap();
        assert_eq!(fs::read(marker).unwrap(), initial);
        assert!(!legacy.join(".m1-music-owner.json").exists());
        assert_eq!(
            fs::read_to_string(legacy.join("personal.txt")).unwrap(),
            "preserved"
        );
        fs::remove_dir_all(fixture).unwrap();
    }

    #[test]
    fn packaged_binary_paths_are_relative_to_the_app() {
        assert_eq!(
            contents_at(Path::new(
                "/Applications/M1-Music.app/Contents/MacOS/acemusic"
            )),
            Some(PathBuf::from("/Applications/M1-Music.app/Contents"))
        );
        assert_eq!(
            contents_at(Path::new(
                "/tmp/another.app/Contents/MacOS/acemusic-desktop"
            )),
            Some(PathBuf::from("/tmp/another.app/Contents"))
        );
        assert!(contents_at(Path::new("/tmp/target/release/acemusic")).is_none());
    }
}
