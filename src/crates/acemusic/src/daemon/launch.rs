//! Turn the computer's recommended plan, the saved choices and this launch's flags into
//! what the model executor is started with.
//!
//! Order of precedence, per setting: a flag of this launch, an environment variable the
//! user set, the saved manual choice, the recommendation. A setting nobody chose and no
//! plan covers stays at the executor's own default.
use acemusic::hardware::Hardware;
use acemusic::models::mlx_precision;
use acemusic::plan::{self, Plan};
use serde_json::{Value, json};
use std::path::Path;

/// What the user gave on the command line for this launch.
#[derive(Default)]
pub struct Flags {
    /// `--bits` was given for this launch.
    pub bits: bool,
    /// The MLX width last applied with the page's precision switch (4, 8 or 16), from the
    /// settings file's `mlx_bits`.
    pub mlx_bits: Option<u8>,
    pub target: Option<std::path::PathBuf>,
    pub staged: bool,
    /// A backend, worker commands or a proxy that the plan does not describe.
    pub other_runtime: bool,
}

pub struct Launch {
    /// Executor arguments to add to those the flags already give.
    pub arguments: Vec<String>,
    /// Environment variables for the executor and its workers.
    pub environment: Vec<(String, String)>,
    pub staged: bool,
    /// For `GET /api/launch` and the log: what was found, recommended and applied.
    pub report: Value,
}

/// The staged 4B LM is unloaded before DiT, so its peak is independent of XL.
/// YuE2 shares the AR prefix with NAR and benefits from the same 8-bit floor.
pub fn music_mlx_bits(
    step_lm: Option<&str>,
    staged: bool,
    ram: Option<u64>,
    available: Option<u64>,
) -> &'static str {
    if available.is_some_and(|bytes| bytes < (8 << 30)) {
        return "4";
    }
    let minimum = if step_lm.is_none() || staged { 16 } else { 24 };
    if step_lm == Some("0.6B") || ram.is_some_and(|bytes| bytes >= (minimum << 30)) {
        "8"
    } else {
        "4"
    }
}

/// Each depth uses its own cache layout. Resolve the choice before starting workers.
pub fn core_depth(
    flag: Option<u8>,
    env: Option<&str>,
    saved: &Value,
) -> anyhow::Result<(u8, &'static str)> {
    if let Some(depth) = flag {
        return Ok((depth, "cli"));
    }
    if let Some(text) = env {
        let depth = text
            .parse::<u8>()
            .ok()
            .filter(|n| (1..=3).contains(n))
            .ok_or_else(|| anyhow::anyhow!("ACEMUSIC_LOOP_DEPTH must be 1, 2 or 3"))?;
        return Ok((depth, "env"));
    }
    if let Some(value) = saved.get("loop_depth") {
        let depth = value
            .as_u64()
            .filter(|n| (1..=3).contains(n))
            .ok_or_else(|| anyhow::anyhow!("Saved loop_depth must be 1, 2 or 3"))?;
        return Ok((depth as u8, "settings"));
    }
    Ok((2, "default"))
}

/// `saved` is the settings file's `launch` object: `{"mode": "auto" | "manual" | "off", ...}`
/// with, in manual mode, any of `settings::LAUNCH_CHOICES`. `environment` reads a variable
/// of this process.
pub fn decide(
    hardware: &Hardware,
    flags: &Flags,
    saved: &Value,
    models: &Path,
    environment: &dyn Fn(&str) -> Option<String>,
) -> Launch {
    let recommended = plan::recommend(hardware);
    let mode = match saved["mode"].as_str() {
        Some("manual") => "manual",
        Some("off") => "off",
        _ => "auto",
    };
    let mut report = json!({
        "hardware": hardware,
        "recommended": recommended,
        "mode": mode,
        "applied": Value::Null,
        "notes": [],
    });
    let mut launch = Launch {
        arguments: vec![],
        environment: vec![],
        // An explicit --staged also applies when automatic configuration is off.
        staged: flags.staged,
        report: Value::Null,
    };
    let off = mode == "off"
        || flags.other_runtime
        || environment("ACEMUSIC_AUTO_CONFIG").as_deref() == Some("0")
        || recommended.is_none();
    // The page's precision switch remains a user choice when hardware tuning is off.
    // Keep explicit CLI settings and unrelated backends out of this selection.
    let mlx = recommended.is_some();
    let saved_bits = flags.mlx_bits.filter(|bits| mlx_precision(*bits).is_some());
    let width = if mlx && !flags.other_runtime && !flags.bits {
        acemusic::models::flash_mlx_width(models, saved_bits, flags.target.is_some())
            .filter(|bits| saved_bits.is_some() || *bits != 4)
    } else {
        None
    };
    if let Some(bits) = width {
        launch.arguments.extend(["--bits".into(), bits.to_string()]);
    }
    if off {
        if let Some(precision) = width.and_then(mlx_precision) {
            report["applied"]["precision"] = json!(precision.name());
        }
        launch.report = report;
        return launch;
    }
    let mut notes: Vec<String> = recommended
        .as_ref()
        .map(|plan| plan.notes.clone())
        .unwrap_or_default();
    // The recommendation as a JSON object, with the saved manual choices laid over it.
    let mut chosen = recommended
        .as_ref()
        .map(|plan: &Plan| json!(plan))
        .unwrap_or_else(|| json!({}));
    if mode == "manual" {
        for (key, value) in saved.as_object().into_iter().flatten() {
            if value.is_null() || !acemusic::settings::LAUNCH_CHOICES.contains(&key.as_str()) {
                continue;
            }
            // The page checks what it saves; a hand-edited file may still hold a value that
            // cannot be used. It is ignored, and the note says so.
            match acemusic::settings::check_launch_choice(key, value) {
                Ok(()) => chosen[key] = value.clone(),
                Err(error) => {
                    notes.push(format!("Ignoring the saved launch choice {key}: {error}"))
                }
            }
        }
    }
    let mut applied = serde_json::Map::new();

    if mlx {
        if let Some(bits) = width
            && let Some(precision) = mlx_precision(bits)
        {
            if let Some(wanted) = saved_bits
                && wanted != bits
            {
                notes.push(format!(
                    "No {wanted}-bit MLX weights in this folder. Loading {bits}-bit."
                ));
            }
            applied.insert("precision".into(), json!(precision.name()));
        }
        launch.staged = flags.staged || chosen["staged"].as_bool().unwrap_or(false);
        applied.insert("staged".into(), json!(launch.staged));
        report["applied"] = Value::Object(applied);
        report["notes"] = json!(notes);
        launch.report = report;
        return launch;
    }
    launch.report = report;
    launch
}

/// One line for the service log.
pub fn summary(report: &Value) -> String {
    let gpus = report["hardware"]["gpus"].as_array();
    let gpu = gpus.and_then(|gpus| gpus.first()).unwrap_or(&Value::Null);
    let device = match gpu["name"].as_str() {
        Some(name) => format!(
            "{name}, {:.1} GiB",
            gpu["total_bytes"].as_f64().unwrap_or(0.0) / (1u64 << 30) as f64
        ),
        None => "no supported GPU found".into(),
    };
    let applied = &report["applied"];
    if applied.is_null() {
        return format!("Launch configuration: {device}; nothing chosen automatically");
    }
    format!(
        "Launch configuration ({}): {device}; language model {}, {}",
        report["mode"].as_str().unwrap_or("auto"),
        applied["precision"].as_str().unwrap_or("default"),
        if applied["staged"] == true {
            "staged"
        } else {
            "streamed"
        },
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use acemusic::hardware::{Family, Gpu};

    fn models(names: &[&str]) -> std::path::PathBuf {
        // Tests run at once: each call gets a folder of its own.
        static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let root = std::env::temp_dir().join(format!(
            "acemusic-launch-{}-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed),
            names.join("+")
        ));
        let _ = std::fs::remove_dir_all(&root);
        for name in names {
            std::fs::create_dir_all(root.join(name)).unwrap();
            std::fs::write(root.join(name).join("config.json"), "{}").unwrap();
        }
        root
    }

    fn argument<'a>(launch: &'a Launch, name: &str) -> Option<&'a str> {
        let at = launch.arguments.iter().position(|item| item == name)?;
        launch.arguments.get(at + 1).map(String::as_str)
    }

    #[test]
    fn step_precision_accounts_for_language_model_size_and_unified_memory() {
        assert_eq!(music_mlx_bits(Some("4B"), false, None, None), "4");
        assert_eq!(music_mlx_bits(Some("4B"), false, Some(16 << 30), None), "4");
        assert_eq!(music_mlx_bits(Some("4B"), true, Some(16 << 30), None), "8");
        assert_eq!(music_mlx_bits(Some("4B"), false, Some(24 << 30), None), "8");
        assert_eq!(
            music_mlx_bits(Some("0.6B"), false, Some(8 << 30), None),
            "8"
        );
        assert_eq!(music_mlx_bits(None, false, Some(16 << 30), None), "8");
        assert_eq!(music_mlx_bits(None, false, Some(8 << 30), None), "4");
        assert_eq!(
            music_mlx_bits(Some("4B"), true, Some(64 << 30), Some(6 << 30)),
            "4"
        );
    }

    #[test]
    fn apple_silicon_gets_only_the_order_of_the_stages() {
        let root = models(&["lm", "drafter"]);
        let mac = |chip: &str, gib: u64| Hardware {
            os: "macos",
            arch: "aarch64",
            ram_bytes: Some(gib << 30),
            unified_memory: true,
            gpus: vec![Gpu {
                index: 0,
                vendor: "apple",
                name: chip.into(),
                family: Family::Unknown,
                total_bytes: gib << 30,
                free_bytes: None,
                driver: None,
            }],
            simulated: false,
        };
        let small = decide(
            &mac("Apple M2", 16),
            &Flags::default(),
            &json!({}),
            &root,
            &|_| None,
        );
        assert!(small.staged && small.arguments.is_empty() && small.environment.is_empty());
        assert_eq!(small.report["applied"], json!({"staged": true}));
        assert!(
            summary(&small.report).contains("Apple M2, 16.0 GiB; language model default, staged")
        );
        let large = decide(
            &mac("Apple M5 Max", 64),
            &Flags::default(),
            &json!({}),
            &root,
            &|_| None,
        );
        assert!(!large.staged && large.arguments.is_empty() && large.environment.is_empty());
        // A saved choice to stream anyway is kept; its other fields mean nothing here.
        let saved =
            json!({"mode": "manual", "staged": false, "low_vram": true, "precision": "int8"});
        let streamed = decide(
            &mac("Apple M2", 16),
            &Flags::default(),
            &saved,
            &root,
            &|_| None,
        );
        assert!(
            !streamed.staged && streamed.arguments.is_empty() && streamed.environment.is_empty()
        );
        // The width last applied with the page's switch is loaded again; --bits comes first.
        let bf16 = Flags {
            mlx_bits: Some(16),
            ..Flags::default()
        };
        let kept = decide(&mac("Apple M2", 16), &bf16, &json!({}), &root, &|_| None);
        assert_eq!(argument(&kept, "--bits"), Some("16"));
        assert_eq!(kept.report["applied"]["precision"], "bf16");
        assert!(summary(&kept.report).contains("language model bf16, staged"));
        let given = Flags { bits: true, ..bf16 };
        let flagged = decide(&mac("Apple M2", 16), &given, &json!({}), &root, &|_| None);
        assert!(flagged.arguments.is_empty());
        let unknown = Flags {
            mlx_bits: Some(3),
            ..Flags::default()
        };
        assert!(
            decide(&mac("Apple M2", 16), &unknown, &json!({}), &root, &|_| None)
                .arguments
                .is_empty()
        );

        // The page remembers a width across folder changes. Only fall back if
        // the new folder cannot supply it, and never change a CLI override.
        for (names, preferred, expected) in [
            (vec!["lm-mlx-4bit"], Some(8), "4"),
            (vec!["lm-mlx-8bit"], Some(8), "8"),
            (vec!["lm-mlx-8bit"], None, "8"),
            (vec!["lm-mlx-8bit", "lm-mlx-4bit"], Some(16), "4"),
            (vec!["lm", "lm-mlx-4bit"], Some(8), "8"),
            (vec!["lm", "lm-mlx-8bit"], Some(16), "16"),
        ] {
            let directory = models(&names);
            let mut flags = Flags {
                mlx_bits: preferred,
                ..Flags::default()
            };
            let choose = |flags: &Flags| {
                decide(&mac("Apple M2", 16), flags, &json!({}), &directory, &|_| {
                    None
                })
            };
            assert_eq!(argument(&choose(&flags), "--bits"), Some(expected));
            let off = decide(
                &mac("Apple M2", 16),
                &flags,
                &json!({"mode":"off"}),
                &directory,
                &|_| None,
            );
            assert_eq!(argument(&off, "--bits"), Some(expected));
            let env_off = decide(
                &mac("Apple M2", 16),
                &flags,
                &json!({}),
                &directory,
                &|name| (name == "ACEMUSIC_AUTO_CONFIG").then(|| "0".into()),
            );
            assert_eq!(argument(&env_off, "--bits"), Some(expected));
            flags.bits = true;
            assert_eq!(argument(&choose(&flags), "--bits"), None);
            let explicit = decide(
                &mac("Apple M2", 16),
                &flags,
                &json!({"mode":"off"}),
                &directory,
                &|_| None,
            );
            assert_eq!(argument(&explicit, "--bits"), None);
            std::fs::remove_dir_all(directory).unwrap();
        }
        let off = json!({"mode":"off"});
        let other = Flags {
            other_runtime: true,
            mlx_bits: Some(8),
            ..Flags::default()
        };
        assert!(
            decide(&mac("Apple M2", 16), &other, &off, &root, &|_| None)
                .arguments
                .is_empty()
        );
        let invalid = Flags {
            mlx_bits: Some(3),
            ..Flags::default()
        };
        assert!(
            decide(&mac("Apple M2", 16), &invalid, &off, &root, &|_| None)
                .arguments
                .is_empty()
        );
    }

    #[test]
    fn unknown_host_never_gets_a_gpu_configuration() {
        let hardware = Hardware {
            os: "linux",
            arch: "x86_64",
            ram_bytes: None,
            unified_memory: false,
            gpus: vec![],
            simulated: false,
        };
        let launch = decide(
            &hardware,
            &Flags::default(),
            &json!({"mode":"manual","staged":true}),
            Path::new("."),
            &|_| None,
        );
        assert!(launch.arguments.is_empty());
        assert!(launch.environment.is_empty());
        assert!(launch.report["recommended"].is_null());
    }
}
