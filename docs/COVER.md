# Make a cover

English · [简体中文](i18n/zh/docs/COVER.md) · [日本語](i18n/ja/docs/COVER.md) · [한국어](i18n/ko/docs/COVER.md)

Drag a library song into **Reference song** and describe the arrangement you want. You can also run `acemusic run "Jazz trio" --cover song.wav -o cover.flac`. The active model determines how it follows the song.

- **ACE-Step 1.5 and XL** use both 5 Hz music codes and continuous audio features from the recording. For a native 1.5 song with a compatible checkpoint, the service reuses the saved codes. No SheetSage2 setup is needed. The duration rounds up to a whole second, with a minimum of 10 seconds and a maximum of 600. A shorter duration uses the start of the recording.
- **YuE2** uses the song's ABC score, transcribed by SheetSage2 if needed. Melody-only mode lets the model choose new chords. Select melody and chords to keep the score's chord symbols. The default cover length rounds up to a whole second, capped at 360 seconds. Enter `-1` to let the model choose the ending.
- **Flash** follows an editable ABC score. **ACE-Step 1.0** does not support covers.

## Cover from a score with Flash

A cover keeps a song's melody and chords and changes everything else: style, instruments, voice, lyrics. The model plans the new song from your description, then follows a musical score you give it instead of writing its own, and writes the music from there. The score's tempo, key and metre go into the plan.

**On the page**: upload the song with **Upload audio** in the library (or pick a song you made), open it and press **Cover**. An uploaded song takes its title, lyrics and description (comment) from the file's tags when it has them; otherwise they stay empty, and you can write them in the song view. The first time, the page shows how to install SheetSage2 (below) and asks for its folder; **Check** runs it once to confirm. SheetSage2 then turns the song into a score, which is kept with the song and opens in the score panel, where you can play and edit it. A song this model made with a score uses its own. Then drag the song from the library onto **Reference song** in Create (its lyrics fill an empty lyrics field), write a description, and press **Generate**: the cover follows the score and is as long as the song.

The rest of this section does the same from the command line.

**1. Install SheetSage2 and transcribe the song.** M1-Music uses its embedded Python 3.13 environment for [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) and [MERT-v2-FullSong](https://huggingface.co/m-a-p/MERT-v2-FullSong), with pinned compatible TorchAudio and MIDI dependencies. Request access to both Hugging Face repositories. The optional weights are CC BY-NC 4.0 (non-commercial); they are not part of the installer.

Select SheetSage2 and MERT in the desktop setup, or run:

```sh
acemusic setup --sheetsage2
acemusic sheetsage2 /path/to/models/sheetsage2
```

The folder must contain the exact inventory-pinned model files. No other Python, virtual environment, manual pip installation or FFmpeg is needed for the supported waveform input. Full pinned model weights passed a real eight-second synthetic audio transcription on an M1 Mac mini (MPS); this is not a guarantee of longer-song accuracy. Transcription temporarily releases the generation models and restores them after completion, so wait for readiness before generating. Native Flash and YuE2 follow an editable ABC score; ACE-Step 1.5 supports audio covers without SheetSage2. Review any transcribed score before generating a cover.

**2. Generate the cover** from `cover-score/score.abc`:

```sh
acemusic run "Acoustic folk, fingerpicked guitar, soft female vocal" \
  --score cover-score/score.abc --duration 185 --lyrics-file lyrics.txt -o cover.flac
```

`acemusic run "…" --cover song.mp3` does both steps at once: it uploads the song, has SheetSage2 transcribe it (after `acemusic sheetsage2 FOLDER` has set it up), and makes the cover as long as the original.

Give `--duration` the length of the original song. A cover made this way and transcribed again kept the vocal pitches in 30 of 31 bars and the chords in all of them. On the page, an imported or edited score can also start a cover: **Generate audio from this musical score** then makes a new song from the form. Over HTTP, `POST /api/library/upload` takes an audio file as the body and adds it to the library, `POST /api/sessions/{id}/score` returns a song's score (transcribing it with SheetSage2 when it has none), and that ABC goes as `score` with the other fields of `/api/sessions`.
