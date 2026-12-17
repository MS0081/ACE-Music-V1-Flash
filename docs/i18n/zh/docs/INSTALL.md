# M1-Music 安装与模型

## 系统要求

仅支持 Apple Silicon ARM64 和 macOS 26.2 或更新版本。正式发行仍在验收。应用使用单一内嵌 Python 3.13、MLX/Metal、PyTorch MPS 与 CPU 回退。模型占用取决于所选权重，使用 Setup 或 `acemusic download --dry-run --json` 查看实际大小。内存建议按统一内存及可用空间估算，低容量优先 4-bit 和分阶段生成。

## 安装与使用

待发行验收通过后使用 M1-Music DMG，拖入 Applications 再按需下载模型。不要运行上游其他平台的安装命令，不需另建 Python 环境。

Flash 支持 MLX、MPS/CPU Transformers/PyTorch、兼容 C++；ACE-Step 1.0、1.5 与 YuE2 共用运行环境。SheetSage2/MERT 为可选的非商业转谱模型，见[翻唱说明](COVER.md)。

```sh
acemusic download --model ace-step-1.5 --dry-run --json
acemusic setup --model ace-step-1.5
acemusic service start --model ace-step-1.5
acemusic service stop
```

Flash MLX 启动精度使用 `--bits 4|8|16`，模型下载精度使用 `--precision int4|int8|bf16`。ACE-Step 1.5 可选 LM、DiT 与 VAE，见[模型指南](MODELS.md)和[最新 CLI 参考](../skills/acemusic/references/cli.md)。

模型、音乐、自定义目录均保存在应用外部，卸载前使用带所有权保护的预览工具，详见[构建与卸载说明](../../../m1-brand.md)。
