# M1-Music 설치와 모델

Apple Silicon ARM64 및 macOS 26.2 이상만 지원합니다. 출시 검증 중이며 내장 Python 3.13, MLX/Metal, PyTorch MPS와 CPU를 공유합니다. 다른 Python 환경을 만들지 않습니다.

검증된 DMG를 Applications에 복사한 후 설정 화면에서 모델을 선택하세요. `acemusic download --dry-run --json`으로 다운로드 크기를 확인하고, 메모리가 작을 때는 4-bit 및 단계별 추론을 권장합니다.

```sh
acemusic download --model ace-step-1.5 --dry-run --json
acemusic setup --model ace-step-1.5
acemusic service start --model ace-step-1.5
acemusic service stop
```

Flash MLX 시작 시 `--bits 4|8|16`, 다운로드 시 `--precision int4|int8|bf16`을 사용합니다. SheetSage2/MERT는 비상업용 선택 모델입니다. [커버](COVER.md), [모델](MODELS.md), [CLI](../skills/acemusic/references/cli.md), [빌드 및 제거](../../../m1-brand.md)를 참고하세요.
