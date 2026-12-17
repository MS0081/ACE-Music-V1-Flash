//! What this computer has, found without Python: before the environment is installed, the
//! command line, the service and the desktop launcher all need the same answer.
use serde::Serialize;
use std::process::{Command, Stdio};

const GIB: u64 = 1 << 30;

/// Stable report field.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Family {
    Unknown,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Gpu {
    pub index: u32,
    pub vendor: &'static str,
    pub name: String,
    pub family: Family,
    pub total_bytes: u64,
    pub free_bytes: Option<u64>,
    pub driver: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Hardware {
    pub os: &'static str,
    pub arch: &'static str,
    /// Installed system memory; on Apple silicon the GPU shares it.
    pub ram_bytes: Option<u64>,
    pub unified_memory: bool,
    pub gpus: Vec<Gpu>,
    /// Set when ACEMUSIC_SIMULATE_VRAM_GIB replaced the detected GPU memory.
    pub simulated: bool,
}

impl Hardware {
    pub fn gpu(&self) -> Option<&Gpu> {
        self.gpus.iter().find(|gpu| gpu.vendor == "apple")
    }
}

fn run(program: &str, arguments: &[&str]) -> Option<String> {
    let mut command = Command::new(program);
    crate::runtime::quiet_console(&mut command);
    let output = command
        .args(arguments)
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).into_owned())
}

fn ram_bytes() -> Option<u64> {
    if std::env::consts::OS != "macos" {
        return None;
    }
    run("/usr/sbin/sysctl", &["-n", "hw.memsize"])?
        .trim()
        .parse()
        .ok()
}

/// Conservative estimate of readily reclaimable unified memory, not dedicated VRAM.
/// Keep compressed, wired, active and speculative pages out of this estimate.
fn mac_available_memory(text: &str) -> Option<u64> {
    let page_size = text
        .lines()
        .next()?
        .split("page size of ")
        .nth(1)?
        .split_whitespace()
        .next()?
        .parse::<u64>()
        .ok()?;
    let pages = |name: &str| -> Option<u64> {
        text.lines()
            .find_map(|line| line.strip_prefix(name))?
            .trim()
            .trim_end_matches('.')
            .parse()
            .ok()
    };
    pages("Pages free:")?
        .checked_add(pages("Pages inactive:")?)?
        .checked_mul(page_size)
}

/// Detect the computer. Never fails: what cannot be found is absent.
pub fn detect() -> Hardware {
    let os = std::env::consts::OS;
    let arch = std::env::consts::ARCH;
    let ram = ram_bytes();
    let unified = os == "macos" && arch == "aarch64";
    let mut gpus = if unified {
        // The GPU allocates from system memory; how much it may take is the plan's concern.
        vec![Gpu {
            index: 0,
            vendor: "apple",
            name: run("/usr/sbin/sysctl", &["-n", "machdep.cpu.brand_string"])
                .map(|text| text.trim().to_string())
                .unwrap_or_else(|| "Apple silicon".into()),
            family: Family::Unknown,
            total_bytes: ram.unwrap_or(0),
            free_bytes: run("/usr/bin/vm_stat", &[])
                .as_deref()
                .and_then(mac_available_memory)
                .filter(|bytes| ram.is_none_or(|total| *bytes <= total)),
            driver: None,
        }]
    } else {
        Vec::new()
    };
    let simulated = std::env::var("ACEMUSIC_SIMULATE_VRAM_GIB")
        .ok()
        .and_then(|text| text.parse::<f64>().ok())
        .filter(|gib| gib.is_finite() && *gib > 0.0)
        .zip(gpus.first_mut())
        .map(|(gib, gpu)| {
            gpu.total_bytes = (gib * GIB as f64) as u64;
            gpu.free_bytes = None;
        })
        .is_some();
    Hardware {
        os,
        arch,
        ram_bytes: ram,
        unified_memory: unified,
        gpus,
        simulated,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mac_memory_uses_actual_page_size_and_reclaimable_pages() {
        let stats = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100.\nPages inactive: 200.\nPages speculative: 999.\n";
        assert_eq!(mac_available_memory(stats), Some(300 * 16384));
        assert_eq!(mac_available_memory("missing"), None);
        assert_eq!(
            mac_available_memory(&stats.replace("16384", "4096")),
            Some(300 * 4096)
        );
    }

    #[test]
    fn apple_silicon_detection_has_only_the_unified_gpu() {
        let hardware = detect();
        if hardware.os == "macos" && hardware.arch == "aarch64" {
            assert!(hardware.unified_memory);
            assert_eq!(hardware.gpus.len(), 1);
            assert_eq!(hardware.gpu().unwrap().vendor, "apple");
        } else {
            assert!(hardware.gpus.is_empty());
        }
    }
}
