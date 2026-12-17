<a id="make-a-cover"></a>

# 커버 만들기

[English](../../../COVER.md) · [简体中文](../../zh/docs/COVER.md) · [日本語](../../ja/docs/COVER.md) · 한국어

라이브러리에서 곡을 참조곡 영역으로 끌어오고 원하는 편곡을 입력해 생성하세요. 명령줄에서도 `acemusic run "Jazz trio" --cover song.wav -o cover.flac`를 실행할 수 있습니다.

- **ACE-Step 1.5와 XL**은 원곡의 5 Hz 음악 코드와 연속 오디오 특징을 함께 사용합니다. 1.5로 생성한 곡에 호환되는 체크포인트가 있으면 저장된 코드를 재사용합니다. SheetSage2가 필요 없습니다. 길이는 초 단위로 올림하며 10~600초입니다. 더 짧게 지정하면 원곡의 앞부분을 사용합니다.
- **YuE2**는 원곡의 ABC 악보를 사용합니다. 악보가 없으면 SheetSage2로 채보합니다. 기본 길이는 초 단위로 올림하며 최대 360초입니다.
- **Flash**는 편집 가능한 ABC 악보를 따릅니다. **ACE-Step 1.0**은 커버를 지원하지 않습니다.

## Flash에서 악보로 커버 만들기

커버는 곡의 멜로디와 코드를 유지하면서 스타일, 악기, 보컬, 가사 등 나머지를 모두 바꿉니다. 모델은 입력한 설명을 바탕으로 새 곡을 계획한 다음, 직접 악보를 쓰는 대신 제공된 악보를 따라 음악을 만듭니다. 악보의 템포, 조성, 박자는 곡의 계획에 반영됩니다.

**웹 페이지에서**: 라이브러리의 **오디오 업로드**로 곡을 업로드하거나 직접 만든 곡을 선택한 다음, 곡을 열고 **커버 만들기**를 누릅니다. 업로드한 곡은 파일 태그에 제목, 가사, 설명(comment)이 있으면 해당 정보를 가져옵니다. 없으면 빈칸으로 남으며, 곡 화면에서 직접 입력할 수 있습니다. 처음에는 페이지에 SheetSage2 설치 방법(아래 참고)이 표시되고 폴더 경로를 입력하도록 안내합니다. **확인**을 누르면 SheetSage2를 한 번 실행해 정상 작동 여부를 확인합니다. 이후 SheetSage2가 곡을 악보로 변환합니다. 악보는 곡과 함께 보관되며, 악보 패널에서 열어 재생하고 편집할 수 있습니다. 이 모델이 악보를 사용해 만든 곡은 원래 악보를 사용합니다. 그런 다음 라이브러리의 곡을 작곡 패널의 **참고곡**으로 끌어다 놓습니다(가사 입력란이 비어 있으면 해당 곡의 가사가 채워집니다). 설명을 입력하고 **생성**을 누르면 악보를 따르면서 원곡과 길이가 같은 커버가 만들어집니다.

이하에서는 명령줄로 같은 작업을 수행하는 방법을 설명합니다.

**1. SheetSage2를 준비합니다.** M1-Music은 내장 Python 3.13과 고정된 TorchAudio 및 MIDI 의존성을 사용합니다. [SheetSage2](https://huggingface.co/m-a-p/SheetSage2)와 [MERT-v2-FullSong](https://huggingface.co/m-a-p/MERT-v2-FullSong)의 접근 권한을 받은 후 설정 화면에서 선택하세요. 가중치는 CC BY-NC 4.0(비상업용)입니다.

```sh
acemusic setup --sheetsage2
acemusic sheetsage2 /path/to/models/sheetsage2
```

고정된 모델 파일이 필요하며 별도 Python, 가상 환경, pip 설치 또는 FFmpeg는 필요하지 않습니다. 고정된 전체 가중치로 M1 Mac mini(MPS)에서 8초 합성 오디오의 악보 변환에 성공했습니다. 긴 곡의 정확성을 보장하지는 않습니다. 악보 변환 중 생성 모델을 해제하고 종료 후 복구하므로 준비될 때까지 기다리세요. 생성 전에 악보를 확인하세요.

**2. 커버를 생성합니다**. `cover-score/score.abc`를 사용합니다.

```sh
acemusic run "Acoustic folk, fingerpicked guitar, soft female vocal" \
  --score cover-score/score.abc --duration 185 --lyrics-file lyrics.txt -o cover.flac
```

`acemusic run "…" --cover song.mp3`는 두 단계를 한 번에 수행합니다. 곡을 업로드한 다음 SheetSage2로 채보하고(`acemusic sheetsage2 FOLDER`로 미리 설정해야 합니다), 원곡과 길이가 같은 커버를 만듭니다.

`--duration`에는 원곡의 길이를 지정합니다. 이 방식으로 만든 커버를 다시 채보했을 때 31마디 중 30마디에서 보컬 음높이가 유지되었고, 코드는 모든 마디에서 유지되었습니다. 웹 페이지에서는 가져오거나 편집한 악보로도 커버를 만들 수 있습니다. **오디오 생성**을 누르면 입력 양식의 내용을 바탕으로 새 곡을 만듭니다. HTTP에서는 `POST /api/library/upload`가 요청 본문으로 오디오 파일을 받아 라이브러리에 추가합니다. `POST /api/sessions/{id}/score`는 곡의 악보를 반환하며, 악보가 없으면 SheetSage2로 채보합니다. 반환된 ABC는 `score` 필드에 넣어 다른 필드와 함께 `/api/sessions`로 보냅니다.
