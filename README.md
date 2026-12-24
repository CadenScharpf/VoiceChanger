# VoiceChanger for Windows · v0.2

Change your voice live, trigger soundboard clips from a game, and send the mix to Discord through VB-CABLE. Built-in effects run locally. You can also import a compatible RVC v2 model and use it offline.

**[Try the live demo](https://voice-changer.cadenscharpf.com/)** to hear eight voice effects in your browser using a sample or your own recording. Your audio stays on your device.

In v0.2 you can compare voices on one recording, save a version as a snapshot, and put a processed line on the soundboard. During a call, voice edits wait for **Apply live**. Assigned shortcuts still switch immediately.

![VoiceChanger with the Robot preset selected and microphone stopped](docs/voices.png)

## Run from source

This preview targets Windows 11 x64 with 64-bit Python 3.12. AI conversion requires a DirectML-capable GPU. Use headphones to avoid feedback.

```powershell
git clone https://github.com/CadenScharpf/VoiceChanger.git
Set-Location VoiceChanger
python setup_dev.py
.\.venv\Scripts\python.exe app.py
```

Setup downloads pinned dependencies, shared AI components and the isolated model reader. It leaves system drivers alone. For Discord, install the standard [VB-CABLE driver](https://vb-audio.com/Cable/) if it is missing. Private preview works without a cable.

This repository contains the source, starter sounds and [installer build instructions](packaging/BUILD.md). It excludes installer binaries, driver packages and personal voice models.

## First listen

1. Launch **VoiceChanger**. A fresh install starts with Robot selected and the microphone off.
2. Open **Discord setup** and select a physical microphone and headphones. Keep desktop playback on the headphones. Leave calls and stop other cable sources before pressing **Test cable with Spring**. The app sends a short starter clip through CABLE Input, checks for a match at CABLE Output, and clears its test buffer. The mic stays off. Other apps listening to the cable can hear this test. In Discord’s **Voice & Video** settings use **CABLE Output (VB-Audio Virtual Cable)** as input and the headset as output.
3. In **Mic check**, press Record. Leave one second of room tone, then speak for three seconds. Switch voices and adjust pitch, brightness or volume on the same recording. **Match playback levels** helps you compare versions in headphones. Apply your preferred voice with or without the suggested gate and gain. Closing discards the recording. **Add to soundboard** explicitly saves the three processed seconds after calibration to an empty pad.
4. Select **Preview** to hear yourself in headphones. Try a card and choose **Apply voice** or **Cancel**. Adjust pitch and volume, then open **Fine-tune** for brightness, noise gate and effect or index blend. Pitch accounts for the preset’s built-in shift, so the total stays within ±12 semitones. For an imported voice, start at pitch 0 and index blend 0%. If your speaking register is low, compare +5 and +9 semitones.
5. **Send to Discord** ends private preview and sends the processed mix into CABLE Input. Any app listening to the cable can receive it. Leave **Hear myself** off during Discord Mic Test to avoid hearing two copies. Click **Stop sending** or press **Esc** to end transmission. The app never joins a call.
6. Before using a call, ask a friend to listen for clear words, unwanted pauses or echo and the delay between speakers. Try Radio, switch to the local AI voice, and trigger one pad while speaking. They should hear your voice and the clip once each. End Discord Mic Test before the call.

**While sending**, the footer names the live voice. Selecting another card, recalling a snapshot from the menu or changing tuning creates a draft. **Apply live** switches listeners to the draft. **Cancel** discards it. **Preview** stops transmission and plays the draft privately. After applying or cancelling in preview, press **Send to Discord** to transmit again. Stopping a route discards unapplied edits.

Watch for the natural voice warning. A zero effect mix or cancelling the High preset’s +5 shift can pass your original voice. Stopping VoiceChanger leaves Discord on the virtual cable. Select your physical microphone in Discord to speak without this app.

![Helium draft while Robot remains live](docs/audition.png)

## Soundboard and shortcuts

![Soundboard with three starter effects and separate headphone and Discord levels](docs/soundboard.png)

**Soundboard** starts with applause, a buzzer and a spring boing. Click an empty pad or drop in a WAV, MP3 or OGG file up to three minutes long. Files are copied into a private soundboard folder. Use the pad menu to trim, loop, rename, set gain, preview privately, assign a shortcut or remove a clip.

- **Headphones** and **Discord** have independent switches and levels. Master changes both. The Discord side only plays while Send is active. Turning Send on discards clips already playing.
- A second press restarts a pad. Four pads can overlap. Starting a fifth fades out the oldest. **Stop clips** clears loops and leaves the microphone alone.
- If a clip is cut off in Discord, check the Discord slider and mix meter. Hold push-to-talk through the clip. Compare Discord’s noise suppression and voice activity settings one at a time.

| Default keys | Action |
| --- | --- |
| Ctrl+Alt+Backspace | Stop microphone, clips and transmission |
| Ctrl+Alt+M | Toggle microphone mute. Clips can still go out. |
| Ctrl+Alt+S | Stop all clips |
| Esc | Stop everything while the main window has focus |

Use **Snapshots → Save current tuning** to name multiple versions of a voice. Each keeps its own tuning, including effect parameters and chain order. Use the snapshot menu or **Shortcuts** to assign a key. A voice or snapshot shortcut switches immediately and discards a pending draft. No shortcut starts Send.

**Shortcuts** marks unavailable keys. Press Ctrl or Alt with a letter or digit, or choose F1–F11. Clear the shortcut to remove it. Under **Settings → Desktop**, enable the click-through game overlay and choose a corner. It shows the active voice, route, mute state and playing clips over windowed and borderless games. Exclusive fullscreen may hide it. Windows startup, tray minimization and Downloads watching are also opt-in. Closing the main window quits the app.

![Game overlay with a muted mic, a private clip and a live clip](docs/overlay.png)

## Voices and performance

Star a voice to save it in Favorites. Use the dropdown for Recent, AI voices or Effects. Right-click a card for artwork and shortcuts. **Custom → Edit chain** builds a chain of up to four stages. A saved preset keeps its own settings.

**Add voice → Import voice from file** accepts an exported, pitch-guided RVC v2 model in a ZIP or a .pth file and optional matching .index. With a loose index, select both files together. The menu for an imported voice supports rename, attaching an index as a new variant, and removing the local copy. **Add voice → Find in Downloads** lists recent ZIP and PTH candidates in Downloads. You must review each file before import.

**Add voice → Download English demo** offers an optional 55 MB [English VCTK p231 model](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample). The app checks the file’s size and SHA-256 before importing. Use trusted models and clips you have permission to use. Model availability alone does not establish speaker consent.

Use **Settings → AI buffer** while stopped. Start at 80 ms. With the game open, **Auto-tune** tests 60, 80 and 120 ms in order using the chosen index blend. After warmup, it times 32 worker round trips per candidate. It chooses the first buffer with at least 15% headroom at the 95th percentile and no missed deadlines, or 120 ms with a warning if none passes. Settings shows live processing time, jitter, dropouts in the last ten seconds and output underruns. Microphone capture, buffering, VB-CABLE and Discord add further delay.

If a device disconnects, the app stops sending. Reconnect it, check the device names, then deliberately start preview or Send again. Use **Rescan** if necessary. When a worker exits, select the voice again to reload it.

## One installer

The offline **VoiceChanger-Setup.exe** installs under the current user’s Local AppData folder. This unsigned test build includes the desktop runtime, shared AI components and the unchanged VB-CABLE driver package. Leave about 4 GB free plus space for your models. It reuses an existing cable. If the driver is missing, only the included vendor wizard requires administrator approval. Restart Windows if requested. **Finish audio setup** in Settings reopens that step.

[VB-CABLE by VB-Audio](https://vb-audio.com/Cable/) is donationware. You can [support VB-Audio or purchase a license](https://shop.vb-audio.com/en/win-apps/11-vb-cable.html). App updates keep the installation’s private library. The Start menu removal shortcut keeps your settings, imported voices, board files and shared driver.

## Model storage

Raw model parsing runs in a disposable Windows AppContainer. It recognizes a restricted subset of PyTorch tensor metadata and little-endian IVF Flat L2 indexes. The prepared tensors and derived ONNX graph are stored in `.local/voices`. Keep this folder private and do not replace its contents with third-party files. The model runs in a separate worker using DirectML adapter 0 for the feature encoder and decoder and CPU for pitch estimation. The warmup measurement covers processing only. It excludes buffering, virtual cable delay and Discord.

## Tests

Run the offline unit tests from the project directory. The [product spec](SPEC.md) describes the remaining integration and release checks.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

After preparing a local AI voice and setting up VB-CABLE, run the integration checks.

```powershell
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.latency --ms 80
```

The UI test expects a prepared voice and cable endpoints. The latency test runs alternating active and silent blocks through the worker in memory. Use `--trials 16 --blocks 192` to report median and 95th-percentile time to first output across 16 restarts. It excludes Windows devices and Discord.

For a hardware check, close chat and recording apps and stop all routing. Run `.\.venv\Scripts\python.exe -m tests.route --trials 100 --ms 80`. It sends a numeric fixture through VB-CABLE and measures the time from injection or pad trigger to CABLE Output. The p95 targets are 60 ms for effects and pads, 200 ms for AI. Use `--route effects` or `--route pads` without an AI voice. This check excludes the physical mic, speakers and Discord transport.

## Scope and dependencies

See [packaging/BUILD.md](packaging/BUILD.md) to build and test the offline installer. Public redistribution clearance, signing, clean-VM testing, a CPU-only fallback for AI and a two-person quality test remain open. Large changes in GPU load may cause dropouts. The model may sound different across speakers.

- The model architecture in `infer/module` is from [RVC](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc/infer/module), covered by [its MIT license](infer/LICENSE).
- The setup script pins [shared ContentVec and RMVPE models](https://huggingface.co/TigreGotico/voiceclonnx-rvc) by revision and digest.
- [PySide6](https://doc.qt.io/qtforpython-6/licenses.html) provides the interface. Check software, driver and model distribution terms before building an installer.
