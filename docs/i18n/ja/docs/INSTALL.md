# M1-Music のインストールとモデル

Apple Silicon ARM64、macOS 26.2 以降のみ対応します。リリース検証中です。内蔵 Python 3.13、MLX/Metal、PyTorch MPS と CPU を共有し、別の Python 環境を作りません。

検証済み DMG を Applications にコピーし、セットアップでモデルを選択します。ダウンロードサイズは `acemusic download --dry-run --json` で確認できます。低メモリでは 4-bit と段階推論を推奨します。

```sh
acemusic download --model ace-step-1.5 --dry-run --json
acemusic setup --model ace-step-1.5
acemusic service start --model ace-step-1.5
acemusic service stop
```

Flash MLX の起動は `--bits 4|8|16`、ダウンロードは `--precision int4|int8|bf16` を使用します。SheetSage2/MERT は非商用のオプションです。[カバー](COVER.md)・[モデル](MODELS.md)・[CLI](../skills/acemusic/references/cli.md)・[ビルドとアンインストール](../../../m1-brand.md) を参照してください。
