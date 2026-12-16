//! The installed M1-Music app owns its runtime, settings, models and service namespace.
use sha2::{Digest, Sha256};
use std::{
    env,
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
        configured_data_root()?;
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
