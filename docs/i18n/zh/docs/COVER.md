<a id="make-a-cover"></a>

# 翻唱一首歌

[English](../../../COVER.md) · 简体中文 · [日本語](../../ja/docs/COVER.md) · [한국어](../../ko/docs/COVER.md)

把曲库里的歌拖到「参考歌曲」，写好新编曲的描述，点击「生成」。命令行也可以运行 `acemusic run "Jazz trio" --cover song.wav -o cover.flac`。不同模型跟随原曲的方式不同。

- **ACE-Step 1.5 和 XL** 同时使用原曲的 5 Hz 音乐码和连续音频特征。曲库中由 1.5 生成的歌曲如有可用的检查点，会复用保存的音乐码。无需安装 SheetSage2。时长向上取整，最短 10 秒，最长 600 秒。指定更短时长时，从原曲开头截取。
- **YuE2** 按原曲的 ABC 乐谱重新演唱。缺谱时用 SheetSage2 转谱。默认只跟随旋律，选择「旋律与和弦」可保留原谱的和弦标注。默认时长向上取整，最多 360 秒。填写 `-1` 可让模型决定结束位置。
- **Flash** 跟随可编辑的 ABC 乐谱。**ACE-Step 1.0** 暂不支持翻唱。

## 用 Flash 按谱翻唱

翻唱会保留歌曲的旋律和和弦，改变其余一切：风格、乐器、人声、歌词。模型先根据你的描述构思新歌，再按你提供的乐谱继续生成音乐，省去自行编写乐谱的步骤。乐谱的速度、调性和拍号也会写入构思。

**在网页上操作**：点击曲库中的**上传音频**来上传歌曲（也可以选择你生成的歌曲），打开歌曲，点击**翻唱**。如果上传文件的标签中包含标题、歌词和描述（注释），歌曲会自动读取这些内容；没有的字段则留空，你可以在歌曲视图中填写。首次使用时，页面会显示 SheetSage2 的安装方法（见下文），并要求你填写其文件夹路径；点击**检查**会试运行一次，确认能否使用。随后，SheetSage2 会将歌曲转成乐谱，与歌曲一起保存，并在乐谱面板中打开，供你播放和编辑。如果歌曲由本模型生成且带有乐谱，就直接使用它自己的乐谱。接着，将歌曲从曲库拖到创作区的**参考歌曲**上（如果歌词栏为空，会自动填入该歌曲的歌词），写好描述，再点击**生成**：翻唱会遵循乐谱，时长与参考歌曲相同。

本节其余部分介绍如何在命令行中完成同样的操作。

**1. 安装 SheetSage2，将歌曲转成乐谱。** M1-Music 通过同一套内嵌 Python 3.13 运行 [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) 和 [MERT-v2-FullSong](https://huggingface.co/m-a-p/MERT-v2-FullSong)，共享兼容的 TorchAudio、MIDI 依赖。先获得 Hugging Face 两个仓库的访问权；权重采用 CC BY-NC 4.0（仅非商业），不随安装包分发。

在应用 Setup 中选择 SheetSage2 和 MERT，或运行：

```sh
acemusic setup --sheetsage2
acemusic sheetsage2 /path/to/models/sheetsage2
```

模型文件必须与固定清单一致；无需额外 Python、虚拟环境、手动 pip 安装或 FFmpeg。完整锁定权重已在 M1 Mac mini（MPS）成功转谱 8 秒合成音频，并不保证长歌曲的转谱准确性。转谱期间先释放音乐生成模型，结束后自动恢复，待模型就绪再生成。Flash、YuE2 使用可编辑 ABC 乐谱；ACE-Step 1.5 无需 SheetSage2 即可使用音频翻唱。生成之前请检查乐谱。

**2. 生成翻唱**，使用 `cover-score/score.abc`：

```sh
acemusic run "Acoustic folk, fingerpicked guitar, soft female vocal" \
  --score cover-score/score.abc --duration 185 --lyrics-file lyrics.txt -o cover.flac
```

`acemusic run "…" --cover song.mp3` 可以一次完成以上两步：上传歌曲，用 SheetSage2 转成乐谱（需先通过 `acemusic sheetsage2 FOLDER` 完成设置），再生成与原曲时长相同的翻唱。

将 `--duration` 设为原曲时长。按这种方式生成翻唱后，再将其转成乐谱，31 个小节中有 30 个保留了原曲的人声音高，所有小节都保留了和弦。在网页上，也可以用导入或编辑后的乐谱发起翻唱：点击**生成音频**，即可根据表单内容生成新歌。通过 HTTP 操作时，`POST /api/library/upload` 接收以音频文件为请求体的上传，并将其加入曲库；`POST /api/sessions/{id}/score` 返回歌曲的乐谱（如果没有乐谱，则用 SheetSage2 转谱）；然后将这份 ABC 作为 `score` 字段，与其他字段一起提交到 `/api/sessions`。
