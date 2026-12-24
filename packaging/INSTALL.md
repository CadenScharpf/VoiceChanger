# VoiceChanger for Windows · v0.2

## Install and update

Run **VoiceChanger-Setup.exe** on Windows 11 x64 as your normal user. The app installs for this account in `%LOCALAPPDATA%\VoiceChanger`. Allow 4 GB of free space for setup and extra space for imported voices. The package contains the app, Python, Qt, model conversion tools, shared models and audio libraries. No network connection is required for installation. The application uses a DirectML-capable GPU.

The installer reuses a working VB-CABLE installation. If the endpoints are missing, you can have setup open the included VB-Audio driver wizard. Only this step requires Windows administrator approval. Choose **Install Driver** in the wizard and restart Windows to finalize installation. You can decline driver installation and use private preview. Close VoiceChanger and rerun setup when you want to finish driver installation.

Open **VoiceChanger** from Start. Try a built-in effect, import your own compatible RVC v2 voice, or use **Add voice → Download English demo** to review the optional English demo. Test with headphones before enabling transmission. In Discord's **Voice & Video** settings, select **CABLE Output** as the microphone and physical headphones for playback. The app sends to **CABLE Input**. Leave normal desktop playback on a physical device.

**Discord setup** opens the device guide. Leave calls before using **Test cable with Spring**. It sends a short clip through the cable with the mic off and checks for a matching return. Any app listening to the cable can hear it.

**Mic check** lets you compare several voices on the same take. Closing discards the recording. **Add to soundboard** saves the three processed seconds after calibration. Use **Snapshots** to save named tunings and **Shortcuts** to assign keys. The optional game overlay is in **Settings → Desktop**.

Click **Send to Discord** only when ready. Card clicks and tuning changes during transmission wait for **Apply live**. **Cancel** keeps the previous voice. **Preview** stops sending so you can hear the draft privately. Click Send again to resume. Voice and snapshot shortcuts switch immediately. **Mute mic** leaves the soundboard active. Press **Ctrl+Alt+Backspace** to shut down both routes.

The soundboard includes three original sound effects. Add WAV, MP3 or OGG files you have permission to play. Use the menu on each pad for private playback, trim, loop, gain and shortcuts. Only the **Discord** side can broadcast, and only while **Send to Discord** is on.

Close the app before updating. Setup keeps imported voices and settings in the installation's `.local` folder. The Start menu removal shortcut preserves these files and the shared VB-CABLE driver.

## Driver and other components

[VB-CABLE by VB-Audio](https://www.vb-cable.com/) is donationware. You can [support the developer or purchase a license](https://shop.vb-audio.com/en/win-apps/11-vb-cable.html). Setup includes the unchanged standard Windows Pack 46 ZIP. See [VB-Audio distribution terms](https://vb-audio.com/Services/licensing.htm) for conditions on commercial and managed deployments.

The package includes CPython, PySide6 / Qt and shared native dependencies in the runtime folder. Their license files are kept with the libraries. Python package pins and RVC notices are under `notices`. Shared [ContentVec and RMVPE models](https://huggingface.co/TigreGotico/voiceclonnx-rvc) come from revision `7b37aff13712bad07640a3ea22e8d07c1f6ffa9d`. Imported third-party voices are kept separately on your own PC.
