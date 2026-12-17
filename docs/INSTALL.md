# M1-Music installation and models

[中文](i18n/zh/docs/INSTALL.md) · [日本語](i18n/ja/docs/INSTALL.md) · [한국어](i18n/ko/docs/INSTALL.md)

## What you need

- Apple Silicon Mac (ARM64), macOS 26.2 or later. Release acceptance is pending.
- One embedded Python 3.13 runtime with MLX/Metal, PyTorch MPS and CPU fallback. The application must not install another Python or platform-specific GPU runtime.
- Storage varies with selected models. Choose a model and inspect the download size in Setup or `acemusic download --dry-run --json`. The memory planner uses total and available unified memory; smaller Macs prefer 4-bit and staged inference. Estimates for other hardware are not measured results.

## Install

Use the M1-Music DMG after release acceptance. Drag M1-Music to Applications and choose model downloads in Setup. The app bundles inference dependencies and stores weights and songs outside the signed bundle. It never installs a Python environment on first start. For source builds, use the existing pinned toolchain and the [M1 runtime build guide](m1-brand.md); do not run upstream cross-platform installation commands.

Model files default to the product data root. External model or song directories may be configured separately. See the [uninstall guide](m1-brand.md) for safe previews and ownership checks.

## Models

Flash supports MLX, the Transformers/PyTorch baseline on MPS or CPU, and supported C++ recipes. ACE-Step 1.0, ACE-Step 1.5 and YuE2 share the native runtime. The optional SheetSage2/MERT transcription models are non-commercial; see [cover instructions](COVER.md). No separate Python environment is needed.

```sh
acemusic download --dry-run --json
acemusic download --model ace-step-1.5 --dry-run --json
acemusic setup --model ace-step-1.5
acemusic service start --model ace-step-1.5
acemusic service stop
```

Explicit model downloads need user permission and available storage. ACE-Step 1.5 supports `--step-lm 0.6B|4B`, `--step-dit turbo|sft|xl-turbo|xl-sft` and `--step-vae official|scragvae`. Flash MLX accepts `--bits 4|8|16` at service start. Native download precision is `--precision int4|int8|bf16`. Never use removed vLLM runtime flags.

See [model guide](MODELS.md), [CLI reference](../skills/acemusic/references/cli.md), and [audio.cpp](AUDIOCPP.md) for supported model recipes.

## LoRA

Choose **LoRA ＋** beside the running model. Browse the community on Hugging Face, download a matching adapter, then paste the absolute path to its `.safetensors` file or PEFT folder on the service machine. Flash and YuE2 use LM adapters. ACE-Step 1.0 and 1.5 use DiT adapters. Match the 1.5 size and variant.

One standard linear LoRA is active at a time. Strength defaults to 1 and must be above 0 and at most 2. Loading and unloading restart the service. Changing models clears the adapter. Songs keep their LoRA label and strength. To resume, restore the same weights and strength.

For a command-line launch, use `acemusic service start --lora /path/to/style.safetensors --lora-scale 0.75`. Restart from the command line to change that choice. Flash on C++ also needs the Python `gguf` package.
