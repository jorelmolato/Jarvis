# Jarvis

A Windows voice assistant using local speech recognition and a local language model. It can launch explicitly configured executables, open Chrome tabs and websites, and dictate into accessible text fields. Its dark desktop interface includes a system tray icon, settings, and a blue command overlay.

## Run

For the portable build, double-click `Jarvis.exe` inside the `Jarvis` folder. Copy the **whole folder**, including `_internal`, `runtime`, and `models`, to another 64-bit Windows 10 or 11 computer; Python and an internet connection are not needed to run it. Do not copy a personal `config.json` if you want the new computer to start with default settings.

When running from source, double-click `start.cmd`, or run from PowerShell in this directory:

```powershell
.\.venv\Scripts\python.exe -m jarvis.app
```

`start.cmd` uses `.venv-kokoro` instead when that separate environment exists. If running manually, use the Python executable from your Python 3.13 environment.

Click **Start listening**, say **"hey jarvis"**, pause for "Yes?", and then say a request:

- "Open Chrome"
- "Open a new tab"
- "Open Chrome and a new tab"
- "Go to disney plus dot com"
- "Type hello world" (first select an approved text field; say "confirm" after the assistant repeats its understanding)

Website commands open the spoken domain using HTTPS in Chrome, normally in a new tab. Say "dot" between domain labels. Only domains are supported, not paths, searches, ports, or other URL schemes. When speech recognition splits a domain label into multiple words, Jarvis reads the combined domain back and asks for confirmation before opening it. Chrome determines which profile handles the request.

If Jarvis hears a domain but cannot understand the action, it may ask you to repeat only the domain. Check the address it reads back and say "confirm" to open it or "cancel" to stop. If it mishears "dot" or the domain itself, repeat the full request; this recovery cannot correct every recognition error.

Click **Stop listening** to stop listening and cancel pending work. Alternatively, say "hey jarvis", wait for "Yes?", and say "stop listening". Closing or minimizing the window keeps Jarvis running in the system tray; use **Exit** in the tray menu to stop and quit. If no system tray is available, closing the window exits instead. The tray icon and status message indicate whether listening is enabled. The first AI request can take longer while the model loads. Speech recognition and model decisions are imperfect; repeat or simplify a request when asked.

A blue glow appears at the bottom-right of every display during a command, processing, and confirmation. It is click-through and does not indicate actual microphone volume. Some fullscreen games, protected windows, and anti-cheat systems may hide or prevent overlays. The glow can be disabled in settings.

## Settings

Stop listening to edit settings. The **General** tab selects the microphone, wake phrase, Kokoro voice, voice volume, overlay, and whether listening starts when Jarvis is opened. Choose between British and American male and female voices; the default is British George. Listening is off by default. Click **Save settings**; starting listening also saves changes. If a selected microphone is disconnected or no longer uniquely identifiable, Jarvis reports an error instead of silently switching devices. The microphone must support 16 kHz mono input. Wake phrases use lowercase English words; the speech model may not recognize every phrase. Kokoro runs locally on the CPU; stopping during synthesis waits for the current synthesis to finish but prevents subsequent playback.

Use the **Applications** tab to add or remove executables. Use the **Dictation** tab to manage approved field labels. Settings are stored locally in `config.json` beside the executable (or in the source directory). First launch copies `config.example.json` when no configuration exists. Each computer needs its own appropriate paths and microphone selection. The portable folder must be writable to save settings.

Recognized requests, domain-recovery replies, and Jarvis's spoken responses are appended with local timestamps to `history.log` beside the executable (or in the source directory). Wake phrases and confirmation answers are not logged. The log persists until you delete it and may contain sensitive text. Previous requests from before logging was added cannot be recovered. If the log cannot be written, listening stops and Jarvis reports an error. When sharing the portable folder, remove `history.log` if you do not want to share your history.

## Configure apps

In **Applications**, choose an executable and give it a lowercase spoken name. You can also edit `config.json` while the assistant is stopped:

```json
"apps": {
  "chrome": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "my game": "D:\\Games\\Example\\Game.exe"
}
```

Only add applications you trust. Launchers or games that need arguments, protocol URLs, administrator prompts, or custom launch sequences are not supported. The spoken app name must match the configured name. Chrome must be named `chrome`. The new-tab action uses the existing profile and brings a Chrome window to the foreground; if Chrome is closed, say "open Chrome and a new tab" to start it.

Dictation is restricted to the application and exact Windows accessibility label pairs in **Dictation**. The example configuration approves Chrome's `Address and search bar`; accessibility labels can vary by Chrome version and language. To approve another field, add its application in **Applications**, inspect the field's accessible name with a Windows accessibility inspection tool, then add its app name and exact label in **Dictation**. Only approve fields you have checked; matching a label alone does not guarantee a field is nonsensitive.

## Privacy and safety

Audio, speech recognition, and model inference stay on this computer; audio is not intentionally saved, but recognized requests and spoken responses are saved in `history.log` as described above. The main window shows the most recently recognized command so you can spot speech recognition errors. Website commands cause Chrome to make normal network requests, revealing the requested domain to network providers and the destination site. Ollama runs as a child process on a loopback-only port with cloud features disabled and is stopped when the assistant stops. Other processes on this computer may be able to access that local service. Initial setup downloads software and models from the internet. Windows, installed drivers, and other software have their own privacy behavior.

The assistant never executes model-generated shell commands. It only performs the configured actions, asks for confirmation before all dictation, rejects detectable password fields, and rechecks the approved app, field, and window before typing. Unapproved fields and fields without an accessible label are refused. Windows accessibility metadata cannot reliably identify every sensitive field, and another person or a recording may be able to issue or confirm voice commands. Do not leave it listening unattended, use it for secrets, or rely on it as an authentication or security boundary. Text and field labels are spoken aloud during confirmation. Elevated windows, some apps, browser fields, and games may not expose usable accessibility information or accept simulated input. The assistant reports sending keyboard input, not that the app accepted it.

## Setup on another Windows machine

Install 64-bit Python 3.13 and enable microphone permission for desktop apps. Kokoro's current dependency does not support Python 3.14. In PowerShell, from this directory:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path config.json)) { Copy-Item config.example.json config.json }
New-Item -ItemType Directory -Force models, runtime
Invoke-WebRequest https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip -OutFile models\speech.zip
Expand-Archive models\speech.zip -DestinationPath models
Remove-Item models\speech.zip
```

Download the [official Ollama v0.40.22 standalone Windows archive](https://github.com/ollama/ollama/releases/download/v0.40.22/ollama-windows-amd64.zip), verify its SHA-256 is `8c07d3b7cdc20d8d5a5e129b44f2001e1bd55a06623c448ddcfa91673103f0a8`, and extract it to `runtime\ollama` so that `runtime\ollama\ollama.exe` exists. The archive is approximately 1.8 GB; the AI model is approximately 1.9 GB. Then:

```powershell
.\.venv\Scripts\python.exe -m jarvis.setup_model
.\setup-voice.ps1
.\.venv\Scripts\python.exe -m jarvis.app
```

Ollama may use CPU or a supported GPU depending on drivers. The included English Vosk model is small and may misrecognize names or dictation. The bundled defaults use the Qwen2.5 3B model, which has its own license; review it and third-party dependency licenses before distribution. Model files and the local environment are excluded from source control.

## Build a portable folder

After completing setup and downloading the models:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build-portable.ps1
```

The script creates `dist\Jarvis` with an executable, Python dependencies, Ollama runtime, models, and example configuration. It does not copy your personal `config.json` or `history.log`; the recipient configures their own apps and microphone. It refuses to overwrite an existing output folder. The result is several gigabytes; model and runtime sizes vary. Windows SmartScreen or antivirus software may warn about an unsigned executable. CPU speed, GPU acceleration, and driver support vary across PCs.

To build a separate copy without overwriting an existing one, use `.\build-portable.ps1 -Name Jarvis-updated`. If your Python 3.13 environment is elsewhere, pass its executable with `-PythonPath`. Copy your existing `config.json` and, if desired, `history.log` into the new folder to carry them over.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

To also run local AI inference tests (requires the downloaded model), set `$env:JARVIS_TEST_MODEL = "1"` before the command.
