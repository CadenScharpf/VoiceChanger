# Building the offline Windows setup

Use a Windows 11 x64 build machine with CPython 3.12. Run from the project root in PowerShell. The normal build needs the machine's Microsoft-signed .NET Framework compiler, the dependency wheels covered by the project lockfile, and about 8 GB of free build space. When inputs are missing, the developer build can download them. The finished installer works offline.

~~~powershell
python setup_dev.py
.\.venv\Scripts\python.exe packaging\build.py
~~~

The build writes `dist\VoiceChanger-Setup.exe` and `dist\VoiceChanger-Setup.sha256`. The offline payload is a ZIP following a small Windows application. The application verifies the entire ZIP against its compiled SHA-256 before extraction. A checksum catches corruption. It does not authenticate the publisher. The local installer is unsigned.

## Rebuild after editing application files

~~~powershell
.\.venv\Scripts\python.exe packaging\build.py --refresh
~~~

This reuses the verified base archive in `work\package`, recompiles setup and refreshes the project source, icon, voice artwork, starter pad WAVs and installation notes. Use a full build after changing the dependency lock, ONNX assets, Python runtime, VB-CABLE version, or base archive rules. `--skip-smoke` skips extraction and runtime testing for quick iterations. Integrity verification still runs.

The default smoke test calls the actual extraction code in a temporary workspace and runs the packaged interpreter with a minimal search path. It checks Qt, WAV and MP3 support, the RVC engine, DirectML provider availability, worker startup, ONNX export and a failed import in a disposable AppContainer. It does not install the app, run the driver wizard, record audio, open a Discord call or load a user voice. For a read-only package integrity check, run the setup executable with the `/verify` argument and check its exit code.

## Release checklist

- Confirm the exact vendor terms for the intended distribution, including [VB-Audio's donationware conditions](https://vb-audio.com/Services/licensing.htm), Qt, native dependencies and shared model licenses. Preserve the component license notices. This build uses the unmodified VB-CABLE Pack 46 ZIP, pinned by SHA-256. The compiler and vendor driver signature are checked when building.
- Test on a clean offline Windows VM and an existing VB-CABLE installation. Check elevation denial, the vendor restart, user data preservation during repair, user shortcuts, private preview, Discord transmission and removal. The test build leaves user data, the maintenance stub and shared drivers in place.
- The current format expects the ZIP to end at EOF. Adapt the payload locator to handle an appended Authenticode certificate before signing and publishing a production setup. Verify any signed build on a separate machine.
