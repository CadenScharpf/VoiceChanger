# VoiceChanger for Windows

**Windows preview · Product requirements and current status**

## Current build · v0.2

The main view shows the selected voice, pitch, volume and private mic check. **Fine-tune** opens the additional controls available for that voice. **Add voice** groups local import, Downloads and the optional English model. Preview and Send are always accessible. Live meters and mute controls appear only while a route is active. Detailed timings are in Settings.

Playback uses the Windows high-resolution performance counter and a bounded startup delay based on processing times. A soft limiter keeps the final mix below full scale. A five-millisecond ramp smooths volume changes. The gate holds word endings for 120 ms and fades over 60 ms. The AI worker skips digital silence after draining two blocks. Pitch repair corrects isolated octave jumps and fills a single missing estimate only between stable voiced frames.

| Area | Implemented in the preview |
| --- | --- |
| Voice library | Search, favorites, recents, artwork, separate tuning and a global shortcut per voice. Import a trusted RVC v2 ZIP or a PTH with an optional index. Review recent Downloads candidates on demand or opt into watching that folder. |
| Live voice | Natural, Radio, Robot, Demonic, Helium, Deep, Echo, Megaphone and High, plus a four-stage custom chain. During Send, card selection and tuning create a draft. Apply live commits it, Cancel discards it, and Preview stops transmission. Voice and snapshot shortcuts switch immediately. |
| Voice setup | Compare voices and tuning on a single four-second take, with optional level matching. Save three seconds to an empty pad on explicit request. The AI buffer test tries 60, 80 and 120 ms using 32 paced worker round trips per candidate. Require 15% headroom at p95 and no processing deadlines missed. |
| Game overlay | Optional click-through window in a chosen corner. Show the active voice, mute state and live or private clips. Support windowed and borderless games. |
| Discord setup | Guide device selection and private mic check. On request, send a short Spring clip with the mic off and verify the return at CABLE Output. Refuse a busy cable and clear the in-memory test capture on stop. |
| Browser demo | Reuse the latest recording or upload while switching samples, compare the original, save up to nine named tunings with shortcuts, and add a rendered clip to the board. Audio stays in the tab. Only named settings persist. |
| Soundboard | Twelve local pads for WAV, MP3 or OGG, four simultaneous sounds, per-pad trim, loop, gain and binding. Independent headphone and Discord levels, master level and three starter effects. |
| Windows | Configurable global keys, tray, opt-in sign-in launch, single instance per library, rescan after device loss and explicit rearming. One unsigned offline installer includes the original standard VB-CABLE wizard. |
| AI downloads | Optional [VCTK p231 test model](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample). Download requires confirmation and uses pinned file size and SHA-256. Speaker authorization for general distribution has not been established. No voice-specific weights are bundled. |

This preview stops transmission when switching to a private voice preview or when a route fails. Click Send again to resume. Mic mute leaves clips available. Stop all clears both branches. The default panic key is Ctrl+Alt+Backspace. The displayed processing time excludes Windows buffers, VB-CABLE and Discord.

**Release work remains.** Test a clean Windows machine, full upgrade and removal, sustained game load and two-person speech quality. Verify end-to-end latency against the targets below. Confirm model and driver permissions before publication and sign the finished installer. A CPU-only AI fallback and a commissioned original catalog voice remain design goals.

**The demo** — Import a locally downloaded RVC ZIP and preview it in headphones. Join a Discord call, switch from Radio to the imported voice, then trigger a sound while speaking. A second person should hear the change and the clip together, once each, without hearing their own voice back. Keep the same Discord input selected throughout.

## Problem statement

I want to sound different while talking normally in a game. I need to switch voices, play short clips and silence everything without leaving the game. I also need a private way to hear a voice before anyone else does.

## Solution

Build a Windows 11 x64 desktop app that mixes the processed microphone and soundboard into one virtual microphone. The first build includes live effects, a soundboard, at least one downloadable AI voice, and **local custom voice imports**. Both catalog and imported voices work offline after setup. A user can start with their own model without installing a catalog voice.

### First voice

Use **Add voice → Import voice from file** for a compatible, authorized RVC model. The app keeps the prepared files in a private library on the user's PC. The examples below describe compatibility targets. The repository does not include those models or imply an affiliation with their creators.

| Option | Decision for the first build |
| --- | --- |
| Official Hatsune Miku | Pursue if an authorized real-time model and distribution terms become available. [Crypton's V6 product page](https://sonicwire.com/product/virtualsinger/special/miku-v6?lang=en) excludes VOCALO CHANGER, including the plug-in. The [V6 license, §4](https://sonicwire.com/download/pdf/eula_vsv6pre.pdf#page=5) restricts embedding the product and training generative AI on the product or its synthesized vocals. Buying V6 alone does not enable this feature. |
| Community Miku model | Support the ZIP layout of [Aple's Default, Mellow and Power downloads](https://huggingface.co/aple/HatsuneMikuRVC/tree/main) through the general importer. Let the user keep all three as separate voices. Exclude them from the catalog and installer. The [model card](https://huggingface.co/aple/HatsuneMikuRVC) describes the source voicebanks. Permission for a particular use is unverified. |
| **Virtual Idol** · proposed catalog name | Offer an original bright, high, distinctly synthetic voice. Keep consonants crisp, preserve timing and provide pitch, brightness and pitch smoothing controls. Optimize for conversation in English. Use original naming and artwork. |

For an official edition, [ask Crypton](https://piapro.net/intl/en.html) about a speech-to-speech model or SDK, real-time voice chat, offline use, model downloads, and use of the name and artwork. Track approval for those uses separately.

**Voice sourcing rule** — Check the engine license, model license and consent for the intended use independently. [Amitaro's performer-released RVC voices](https://amitaro.net/synth/rvc/) allow Discord use subject to the creator's conditions, including disclosure when asked. The creator prohibits redistribution and invites developers to discuss integration. For celebrities, [ElevenLabs' Iconic Marketplace](https://elevenlabs.io/iconic-marketplace) takes licensing requests for text-to-speech projects. A local mic converter needs a compatible model and suitable terms.

### One Windows installer

**Release requirement** — One installer must take a clean Windows 11 x64 PC from download to working Discord audio. Include the desktop runtime, shared AI components and the standard VB-CABLE driver package. No separate driver, Python, model tools or package downloads are required for setup. Optional voices can be downloaded in the app or imported from disk.

Use the original, unmodified standard VB-CABLE package for v1. Show its origin, [VB-Audio](https://www.vb-cable.com/), explain that VB-CABLE is donationware, and link to its donation and license options in setup and About. Preserve the distribution terms for the shipped version. [VB-Audio's distribution policy](https://vb-audio.com/Services/licensing.htm) permits embedded silent setup when the donationware conditions apply. The Pack 46 readme requires author agreement for integration. Check that the published grant still covers the shipped package before release. Budget for licenses where professional deployment prevents users from identifying or supporting VB-Audio. Exclude A+B and C+D.

Detect and reuse an existing working pair. Otherwise explain the driver, obtain elevation only for the driver step, verify the vendor signature, install and verify both endpoints. Account for a restart and resume onboarding afterward. Never reboot without consent. If elevation is declined, support private preview and offer **Finish audio setup** in the app. Preserve existing Windows audio defaults. Do not remove a shared cable on uninstall.

Revisit a custom signed virtual microphone if branded device names, exclusive routing or distribution terms justify the development, [Microsoft signing](https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/code-signing-reqs), compatibility testing and ongoing maintenance.

### First run and Discord

1. Choose a physical microphone and headphones. Show input level, start with transmission off, and offer **Hear myself** for private testing.
2. Detect the [VB-CABLE](https://vb-audio.com/Cable/) pair. If missing, offer the bundled setup or repair flow and **Rescan**. Keep private preview available.
3. Show the device choices below with the actual Windows device names. [VB-CABLE's manual](https://vb-audio.com/Cable/VBCABLE_ReferenceManual.pdf#page=3) explains the two ends of the cable.

| Setting | Device |
| --- | --- |
| VoiceChanger input | Physical microphone |
| VoiceChanger send | **CABLE Input** (playback device) |
| Discord → Voice & Video → Input Device | **CABLE Output** (recording device) |
| Discord output and VoiceChanger monitor | Physical headphones |

4. Import a local model or download a catalog voice. Preview it, apply it, then enable **Send**. Turn off local monitoring during [Discord's Mic Test](https://support.discord.com/hc/en-us/articles/360020641332-Mic-Testing) to avoid hearing two copies. Test speech and a clip, then stop the test before joining a call.
5. If a clip vanishes, check the send meter first. While using [Push to Talk](https://support.discord.com/hc/en-us/articles/211376518-Voice-Input-Modes-101-Push-to-Talk-Voice-Activated), hold the key for the whole clip. With Voice Activity, check sensitivity. Try disabling [Krisp](https://support.discord.com/hc/en-us/articles/360040843952-Krisp-FAQ) if it filters sound effects. Leave Discord settings under user control.

## User stories

1. As a caller, I want independent mic and send meters so I can tell where audio stops.
2. As a caller, I want Natural, Radio, Robot, Deep and High presets so I can switch quickly without a download.
3. As a caller, I want to see the AI voice's size, source, terms and hardware check before installing it so I can decide whether to download it.
4. As a caller, I want to preview the AI voice privately and save my adjustments so I can reproduce the sound next time.
5. As a player, I want to drop local WAV or MP3 files onto pads, rename them, trim start and end points and balance levels so a clip never needs a separate player.
6. As a player, I want global shortcuts for pads, voice selection, mic mute, stopping clips and silencing everything so I can stay in the game.
7. As a player, I want a visible warning for an unavailable shortcut so I can reassign it before a call.
8. As a caller, I want to mute my mic and still play clips so my room stays private.
9. As a caller, I want to hear clips locally without hearing my delayed voice so I can time reactions.
10. As a caller, I want the app to silence my mic if conversion fails so my natural voice stays private.
11. As a returning user, I want devices, pads, gains, shortcuts and voice settings restored so I can start quickly.
12. As a user, I want to remove downloaded voices, custom voices and imported clips without deleting my original files.
13. As a caller, I want to drop a model ZIP directly into Voices so I can use it without extracting files or installing Python.
14. As a caller, I want to add a standalone voice and attach its optional index later so I can try it quickly.
15. As a player, I want each custom voice to remember its settings and hotkey so I can switch variants mid-call.
16. As a user, I want an explanation when a model fails to import so I can fix it while the current voice keeps working.

## Implementation decisions

### Audio routing and controls

```text
Physical mic → input gain → effect OR local AI → mic mute ─┐
                                                          ├→ mix → limiter → Send → CABLE Input
Soundboard → per-pad gain → board volume ──────────────────┘

Headphones ← separate monitor mix of selected sources and private previews
```

Only the mic passes through the voice processor. Exclude desktop audio and Discord playback. Block selecting the cable as the source mic or monitor. Warn if Windows routes normal playback into the cable, since other apps could then reach Discord.

Keep **Send**, **Mute mic**, **Stop clips**, **Panic** and both meters visible above the voice selector and soundboard. Give speech and clips separate headphone switches. **Hear myself** mirrors the active voice without changing Send. **Preview** auditions a candidate privately. Mark the preview clearly and discard its buffered audio before resuming transmission.

| Action | What reaches the virtual mic | What changes locally |
| --- | --- | --- |
| Select Natural | Unprocessed speech plus clips, subject to mute and Send | Clearly label the natural voice |
| Preview a voice or clip | No preview audio. Private voice audition stops Send. A private pad preview leaves an existing mic route alone. | Headphones only. Apply or cancel a voice draft, then explicitly press Send to resume. |
| Mute mic | Clips only | Silence mic monitoring too |
| Stop clips | Current mic state continues | Stop every pad and clip preview |
| Panic | Silence from this app | Stop playback, flush queues, disable monitoring and latch Send off until explicitly enabled |

Use a 12-pad starter board. A second press restarts the same pad. Allow four different pads to overlap and fade out the oldest on a fifth. With Send off, pads play locally only. Never forward a clip already in progress when Send is enabled. Show active pads, selected voice, mute and Send states even when minimized to the tray. Use [Windows global hotkeys](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey) with key repeat disabled.

### Windows audio engine

Use shared, event-driven [WASAPI](https://learn.microsoft.com/en-us/windows-hardware/drivers/audio/low-latency-audio) with a 48 kHz floating-point mono mix. Negotiate device periods, resample at device and model boundaries, and compensate for independent device clocks. Decode clips and prepare models off the audio thread. Bound all queues. A hard deadline miss yields silence on the affected branch. Discard stale frames.

Run inference in a separate local worker. Warm the new voice before switching. A failed switch leaves the previous selection intact. If the active worker fails, mute the mic, keep clips usable and require an explicit retry or preset selection. Never switch to Natural automatically. Losing the cable or resuming from sleep disables Send and clears queued audio. Losing the physical mic mutes that branch. Never silently select another device.

### What the files do

[Retrieval-based Voice Conversion (RVC)](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) changes the tone of speech as it comes in. A voice model supplies the learned characteristics of the target voice. The speaker supplies the words and delivery. No typing or transcription is needed.

| File | What it does |
| --- | --- |
| WAV or MP3 | Plays a fixed recording on the soundboard. |
| JSON preset | Stores effect settings such as pitch, filters and gain. |
| RVC `.zip` | A package containing one or more voice files, sometimes spread across subfolders. Drop the whole ZIP into Voices. |
| RVC `.pth` | Contains learned voice weights for a compatible conversion engine. Use the inference export described in the [RVC FAQ](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/blob/main/docs/en/faq_en.md). |
| RVC `.index` | Optional lookup data for the matching voice. [Disable retrieval](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/blob/main/docs/en/cli.md) when absent. |
| ONNX model and manifest | Proposed app download. The manifest identifies the model version, required speech encoder and pitch estimator, sample rates, runtime compatibility, checksums, source, credits and terms. |

### Local custom voice import

1. **Choose a file.** Open **Add voice → Import voice from file** or drag in a ZIP, a loose RVC inference `.pth`, or a `.pth` and `.index` together. Start with RVC v2. Identify the architecture and sample rate from validated model data. Explain unsupported formats, training checkpoints and index-only selections.
2. **Find the voice.** Search subfolders inside the ZIP without requiring manual extraction. Match the voice and index by voice name and compatible dimensions. Show both filenames. If several candidates fit, let the user select a voice and its index or continue without retrieval. Never guess between ambiguous matches.
3. **Review and prepare.** Show an editable name, local storage requirement, available model metadata and any required shared components. Offer **Skip index** before unpacking the index. Keep retrieval off if skipped, missing or incompatible. Later, **My voices → Attach index** can read the original ZIP or a loose index. Report progress and support cancellation without disturbing a call.
4. **Try privately.** Run a short compatibility and latency check, then offer headphone-only preview. Start pitch shift at zero semitones. Let the user adjust pitch and, when an index is attached, retrieval strength. Show a clear warning if the PC cannot keep up. Import never enables Send or changes the active voice by itself.
5. **Save and switch.** Store the prepared copy under **Voices → My voices** with a **Local** badge. Save settings and optional shortcut per voice. **Apply** or the assigned hotkey uses the normal switching path. Reopening the app works after moving the original ZIP. Detect repeat imports by content and offer to reuse the installed copy. Removing an active voice first mutes the mic, then removes the app's copy, cached files and shortcut.

**Miku example** — Drop in `miku_default_rvc.zip`. The importer should find `miku_default_rvc.pth` under `weights` and the matching `.index` deeper under `logs`. Suggest **Miku Default** as an editable local name. Use the same workflow for Mellow and Power, regardless of file order.

| [Community archive](https://huggingface.co/aple/HatsuneMikuRVC/tree/main) | ZIP size | Voice weights | Optional index, unpacked |
| --- | ---: | ---: | ---: |
| `miku_default_rvc.zip` | 382 MB | 55 MB | 549 MB |
| `miku_mellow_rvc.zip` | 286 MB | 55 MB | 389 MB |
| `miku_power_rvc.zip` | 897 MB | 55 MB | 1.41 GB |

Sizes are rounded from the ZIP directories at revision `7811947`. The file layout was checked. Model compatibility, quality, rights and speed remain unverified. Skipping the index saves local storage and memory after download. It does not reduce the size of the original ZIP.

### Local processing and privacy

- Ship the conversion tools and shared speech components with the full Windows installer. Support importing, previewing, storing and running a model with networking disabled. No account, catalog approval or third-party runtime installation is required. Never upload a custom model, filename, hash, settings or microphone audio. Discord receives the mix through the selected virtual microphone when Send is on.
- Treat local files as untrusted. Use a disposable, [isolated Windows process](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) with no network or microphone access, access only to selected inputs and a staging area, and explicit memory, time and disk limits. Reject unsafe paths, links, encrypted archives and excessive expansion. Extract only the selected files. Set limits high enough for the Power archive above.
- Use a restricted weights-only reader and an allowlist of supported RVC tensor layouts. Never fall back to unrestricted pickle loading. Validate model dimensions, speaker configuration, pitch mode and sample rate before constructing the local runtime model. [PyTorch documents the limits of weights-only loading](https://docs.pytorch.org/docs/stable/notes/serialization). Parse any [FAISS index](https://github.com/facebookresearch/faiss/wiki/Index-IO%2C-cloning-and-hyper-parameter-tuning) inside isolation, validate its dimensions and resource needs, and keep raw third-party files away from the audio process.
- Store validated runtime assets only after a successful test. On cancellation, insufficient space, timeout or failure, remove staged data, preserve the active voice and explain the next step. If only the index fails, offer **Continue without index**. Local import does not grant usage rights or publish the model.

### Catalog voice and shared runtime

**First catalog audition candidate** — [Nekochu's VCTK p231 files](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample/tree/main/F/p231) include `Fp231.pth` (55.2 MB) and a matching 150 MB index. Begin with retrieval disabled. The [model card](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample) lists Apache 2.0 and cites the [English VCTK corpus](https://datashare.ed.ac.uk/items/30e7453c-9ea8-48b4-8e18-f96d0dc62928). Validate its sound, conversion speed and redistribution terms. If unsuitable, use a performer who agrees to training and distribution.

Prepare reviewed [RVC exports](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion/blob/develop/rvc/modules/onnx/export.py) for catalog voices before distribution. Prepare imported voices locally in the isolated worker. Test both paths on CPU and Radeon using [Windows ML and ONNX Runtime](https://learn.microsoft.com/en-us/windows/ai/new-windows-ml/overview). Choose the fastest stable configuration on the actual device.

Download catalog voices only on request. Verify each catalog file against a trusted manifest before activation. Keep the previous working version if installation is interrupted. Keep microphone audio in memory. Discord handles the call separately.

## Testing decisions

Test the complete signal path with known inputs, observable output and a second Discord listener. Record the Windows build, CPU, GPU and audio buffer used in each test. All timing figures below are proposed targets, pending measurement.

| Check | Pass condition |
| --- | --- |
| One installer | On a clean Windows VM with no Python or VB-CABLE and network disabled, one installer sets up the app, shared models and cable. After any requested restart, import a local ZIP and verify the signal at CABLE Output. Repeat with an existing cable, declined elevation, repair and uninstall. Preserve existing audio defaults and shared devices. |
| Catalog installation | Install a voice from the download screen, restart offline and convert a new sentence. Replacing it with a corrupted download fails safely. |
| Local ZIP import | On a clean offline installation, use a permitted RVC v2 test model in the nested Miku layout. Reverse entry order, import, preview, apply, move the ZIP and restart. Conversion and the saved shortcut still work. No network request occurs. |
| Index handling | Import a loose `.pth`, then attach its matching index. Test missing, oversized, mismatched and ambiguous indexes. Conversion works with retrieval off. Test a valid 1.41 GB index within the supported limits. |
| Import failure | Cancel during preparation and try a corrupt archive, unsafe paths and an unsupported checkpoint. The current voice and soundboard continue. The importer clears temporary data, adds no voice and writes nothing outside staging. |
| Voice quality | Compare the downloaded voice with a pitch-only effect at matched volume on the same phrases. Have the listener identify which sounds more like a bright synthetic singer speaking. Record preference and any harsh consonants, warbling or lost words before selecting the default. |
| Two-person Discord call | Listener distinguishes Natural, Radio, the catalog voice and a locally imported AI voice on the same input. They understand at least 9 of 10 short callouts and hear a simultaneous clip once at its original pitch. |
| Privacy | Private previews, desktop playback and the other caller never appear in an isolated cable capture. Mute, Stop clips and Panic match the table above. |
| Faults | Terminate the AI worker, unplug the mic, remove the cable and resume after sleep. Verify no unintended raw speech, stale playback or device substitution. |
| Delay | Across 100 warmed-up trials, measure from microphone capture or pad trigger to the corresponding onset at CABLE Output. Target 95th percentile ≤60 ms for effects and pads, ≤200 ms for AI. Report Discord transport separately. |
| Sustained use | Run a 30-minute call with a game in focus. Exercise all shortcuts, overlapping pads and voice switches. Require no crashes, growing delay, audible clipping or persistent dropouts. |

## Out of scope

Training inside the app, a public model marketplace, cloud inference, Discord account access, bots, a custom Windows driver, and ports to other operating systems.

## Further notes

**Build first** — Prove the local ZIP import through Discord with one permitted model. Compare CPU and GPU latency. Follow with a radio effect, one hotkey pad and gaming load tests. Include the single installer, catalog download, full board and preset library in the first release.
