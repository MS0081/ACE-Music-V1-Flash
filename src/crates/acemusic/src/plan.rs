//! The launch configuration recommended for a computer: language-model precision, streamed
//! or staged, and the memory switches. One table, used by the service when it starts, by
//! the command line and by the desktop launcher.
use crate::hardware::Hardware;
use serde::Serialize;
use std::path::{Path, PathBuf};

const GIB: u64 = 1 << 30;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Precision {
    Bf16,
    Int8,
    Int4,
    Fp8,
    Mxfp8,
}

impl Precision {
    pub const ALL: [Precision; 5] = [
        Precision::Bf16,
        Precision::Int8,
        Precision::Int4,
        Precision::Fp8,
        Precision::Mxfp8,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Precision::Bf16 => "bf16",
            Precision::Int8 => "int8",
            Precision::Int4 => "int4",
            Precision::Fp8 => "fp8",
            Precision::Mxfp8 => "mxfp8",
        }
    }

    pub fn parse(text: &str) -> Option<Self> {
        Self::ALL
            .into_iter()
            .find(|precision| precision.name() == text)
    }

    /// The language model's folder inside the models directory.
    pub fn directory(self) -> &'static str {
        match self {
            Precision::Bf16 => "lm",
            Precision::Int8 => "lm-int8",
            Precision::Int4 => "lm-int4",
            Precision::Fp8 => "lm-fp8",
            Precision::Mxfp8 => "lm-mxfp8",
        }
    }

    /// What to load when this precision is not installed, most suitable first. Every entry
    /// needs no more memory than the one asked for and runs on the same GPUs.
    pub fn substitutes(self) -> &'static [Precision] {
        match self {
            Precision::Bf16 => &[Precision::Int8, Precision::Int4],
            Precision::Int8 => &[Precision::Int4],
            Precision::Int4 => &[],
            Precision::Fp8 => &[Precision::Int4],
            Precision::Mxfp8 => &[Precision::Fp8, Precision::Int4],
        }
    }
}

/// How well a row of the table is known.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Basis {
    /// Run on a GPU of this size.
    Measured,
    /// Run on a larger GPU with part of its memory occupied.
    Emulated,
    /// Derived from the neighbouring rows; not run.
    Estimate,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Drafter {
    Yes,
    /// It fits by the numbers, but the row was measured without one.
    Untested,
    /// Measured slower than decoding one token at a time, so it is never loaded.
    Unprofitable,
}

/// Which programs run the models; it decides which of a plan's fields mean anything.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Runtime {
    Mlx,
}

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Plan {
    pub runtime: Runtime,
    /// False when the GPU is below what any row covers; the other fields then describe the
    /// smallest configuration there is.
    pub supported: bool,
    pub tier: &'static str,
    pub precision: Precision,
    /// The language model writes the whole song and leaves the GPU before the audio models
    /// start; otherwise windows are rendered while it writes.
    pub staged: bool,
    pub drafter: Drafter,
    pub low_vram: bool,
    pub split_vocab: bool,
    pub decoder_half: bool,
    pub audio_vram_gib: Option<f64>,
    pub kv_cache_memory_bytes: u64,
    pub gpu_memory_utilization: f64,
    pub basis: Basis,
    pub notes: Vec<String>,
}

/// Apple Silicon throughput profile.
pub fn for_apple(chip: &str) -> Plan {
    let words: Vec<&str> = chip.split_whitespace().collect();
    let large = words.iter().any(|word| matches!(*word, "Max" | "Ultra"));
    let measured = if large {
        words.contains(&"M5") && words.contains(&"Max")
    } else {
        words.contains(&"M2") && !words.contains(&"Pro")
    };
    let mut notes = Vec::new();
    if !large {
        notes.push(
            "On this chip the audio models render a window more slowly than it plays, so the song \
             is written first and rendered afterwards."
                .into(),
        );
    }
    if !measured {
        notes.push("This configuration is an estimate; it has not been run on this chip.".into());
    }
    Plan {
        runtime: Runtime::Mlx,
        supported: true,
        tier: if large {
            "Apple Max and Ultra"
        } else {
            "Apple silicon"
        },
        // What MLX loads unless the page asks for another: 4-bit, from `lm-mlx-4bit` when
        // it is installed, else quantized from `lm` as it loads.
        precision: Precision::Int4,
        staged: !large,
        drafter: Drafter::Yes,
        low_vram: false,
        split_vocab: false,
        decoder_half: false,
        audio_vram_gib: None,
        kv_cache_memory_bytes: 0,
        gpu_memory_utilization: 0.0,
        basis: if measured {
            Basis::Measured
        } else {
            Basis::Estimate
        },
        notes,
    }
}

/// Use the actual installed unified memory as well as chip throughput. These
/// conservative recommendations are not measurements of every model on small Macs.
fn apple_for_memory(chip: &str, total: u64, available: Option<u64>) -> Plan {
    let mut plan = for_apple(chip);
    if total > 0 {
        plan.tier = match total / GIB {
            0..=8 => "Apple silicon · 8 GiB or less",
            9..=16 => "Apple silicon · 9–16 GiB",
            17..=24 => "Apple silicon · 17–24 GiB",
            25..=32 => "Apple silicon · 25–32 GiB",
            33..=64 => "Apple silicon · 33–64 GiB",
            _ => "Apple silicon · over 64 GiB",
        };
    }
    if total == 0 || total <= 24 * GIB {
        plan.staged = true;
        plan.basis = Basis::Estimate;
        plan.notes.push(format!(
            "{:.0} GiB unified memory: use staged inference to avoid concurrent model allocations. Actual model fit depends on memory available to M1-Music.",
            total as f64 / GIB as f64
        ));
        if total == 0 || total <= 8 * GIB {
            plan.notes.push("This memory capacity is not validated for the full music model; use the smallest available quantized models and short generations.".into());
        }
    }
    if let Some(available) = available.filter(|free| *free < 12 * GIB) {
        plan.staged = true;
        plan.basis = Basis::Estimate;
        plan.notes.push(format!(
            "About {:.1} GiB of unified memory is currently available (estimated from reclaimable pages); use staged inference and close other applications before model loading.",
            available as f64 / GIB as f64
        ));
    }
    plan
}

/// Only Apple Silicon has an automatic product configuration.
pub fn recommend(hardware: &Hardware) -> Option<Plan> {
    if !hardware.unified_memory || hardware.os != "macos" || hardware.arch != "aarch64" {
        return None;
    }
    let gpu = hardware.gpu()?;
    Some(apple_for_memory(
        &gpu.name,
        if hardware.simulated {
            gpu.total_bytes
        } else {
            hardware.ram_bytes.unwrap_or(gpu.total_bytes)
        },
        gpu.free_bytes,
    ))
}

/// The installed language model to load for a wanted precision: that precision's folder,
/// else the nearest one that needs no more memory, else the full-precision model. The
/// note says what was substituted.
pub fn resolve_target(
    models: &Path,
    wanted: Precision,
) -> (Option<PathBuf>, Option<Precision>, Option<String>) {
    let installed = |precision: Precision| {
        let folder = models.join(precision.directory());
        folder.join("config.json").is_file().then_some(folder)
    };
    if let Some(folder) = installed(wanted) {
        return (Some(folder), Some(wanted), None);
    }
    for &substitute in wanted.substitutes() {
        if let Some(folder) = installed(substitute) {
            let note = format!(
                "{} is not installed ({} is missing); loading {} instead.",
                wanted.name(),
                wanted.directory(),
                substitute.name()
            );
            return (Some(folder), Some(substitute), Some(note));
        }
    }
    if wanted != Precision::Bf16
        && let Some(folder) = installed(Precision::Bf16)
    {
        let note = format!(
            "No quantized language model is installed ({} is missing); loading the full-precision model, \
             which needs more GPU memory than this configuration assumes.",
            wanted.directory()
        );
        return (Some(folder), Some(Precision::Bf16), Some(note));
    }
    (
        None,
        None,
        Some(format!("No language model found in {}.", models.display())),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn apple_chips_stream_only_with_a_large_gpu() {
        for (chip, staged, basis) in [
            ("Apple M1", true, Basis::Estimate),
            ("Apple M2", true, Basis::Measured),
            ("Apple M2 Pro", true, Basis::Estimate),
            ("Apple M4 Pro", true, Basis::Estimate),
            ("Apple M2 Max", false, Basis::Estimate),
            ("Apple M5 Max", false, Basis::Measured),
            ("Apple M2 Ultra", false, Basis::Estimate),
            ("Apple silicon", true, Basis::Estimate),
        ] {
            let plan = for_apple(chip);
            assert_eq!((plan.staged, plan.basis), (staged, basis), "{chip}");
            assert_eq!(plan.runtime, Runtime::Mlx);
            assert!(!plan.low_vram && !plan.split_vocab && !plan.decoder_half);
        }
    }

    #[test]
    fn apple_memory_constrained_chips_use_staged_inference() {
        let small = apple_for_memory("Apple M5 Max", 16 * GIB, Some(6 * GIB));
        assert!(small.staged);
        assert!(
            small
                .notes
                .iter()
                .any(|note| note.contains("16 GiB unified"))
        );
        assert!(
            small
                .notes
                .iter()
                .any(|note| note.contains("currently available"))
        );
        for gib in [8, 16, 24] {
            assert!(apple_for_memory("Apple M5 Max", gib * GIB, None).staged);
        }
        assert!(!apple_for_memory("Apple M5 Max", 32 * GIB, Some(24 * GIB)).staged);
        assert!(!apple_for_memory("Apple M5 Max", 64 * GIB, None).staged);
        assert!(apple_for_memory("Apple M5 Max", 64 * GIB, Some(6 * GIB)).staged);
        assert_ne!(
            apple_for_memory("Apple M5 Max", 8 * GIB, None).tier,
            apple_for_memory("Apple M5 Max", 16 * GIB, None).tier
        );
    }

    #[test]
    fn the_installed_model_nearest_the_wanted_one_is_loaded() {
        let root = std::env::temp_dir().join(format!("acemusic-plan-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let install = |name: &str| {
            std::fs::create_dir_all(root.join(name)).unwrap();
            std::fs::write(root.join(name).join("config.json"), "{}").unwrap();
        };
        assert_eq!(resolve_target(&root, Precision::Int8).0, None);
        install("lm");
        let (folder, precision, note) = resolve_target(&root, Precision::Int8);
        assert_eq!(
            (folder, precision),
            (Some(root.join("lm")), Some(Precision::Bf16))
        );
        assert!(note.unwrap().contains("needs more GPU memory"));
        install("lm-int4");
        let (folder, precision, note) = resolve_target(&root, Precision::Mxfp8);
        assert_eq!(
            (folder, precision),
            (Some(root.join("lm-int4")), Some(Precision::Int4))
        );
        assert!(note.unwrap().contains("loading int4 instead"));
        install("lm-int8");
        assert_eq!(
            resolve_target(&root, Precision::Int8),
            (Some(root.join("lm-int8")), Some(Precision::Int8), None)
        );
        // A full-precision request never loads something else silently.
        assert_eq!(
            resolve_target(&root, Precision::Bf16).1,
            Some(Precision::Bf16)
        );
        std::fs::remove_dir_all(&root).unwrap();
    }
}
