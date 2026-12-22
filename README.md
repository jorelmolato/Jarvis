# Jarvis

A Windows voice assistant using local speech recognition and a local language model. It can open apps listed in Windows AppsFolder, open Chrome tabs and websites, click recognizable text in the active application, activate accessible controls on the active Chrome page, and dictate into accessible text fields. Its dark desktop interface includes a system tray icon, settings, and a translucent command edge glow.

The animated waveform in the assistant window is decorative; it does not reflect microphone activity.

Vosk detects the wake phrase and speech endpoints; faster-whisper's English small model transcribes commands and spoken replies locally on the CPU. Transcription can take a little time after you stop speaking.

For a detailed explanation of the command flow, see [technical.md](technical.md).

## System requirements and performance

These are rough estimates, not tested minimum requirements:

| | Starting estimate | Recommended |
| --- | --- | --- |
| Operating system | 64-bit Windows 10 or 11 | Windows 11 |
| Processor | Modern 4-core CPU | 6-core CPU or better |
| Memory | 8 GB RAM | 16 GB RAM or more |
| Storage | 8 GB free | 10 GB or more on an SSD |
| GPU | Optional | Supported GPU with 6-8 GB VRAM |

A GPU is not required: Ollama can run the language model on the CPU. Integrated GPUs typically share system RAM, and whether Ollama can use them depends on the GPU, drivers, and bundled Ollama version. If GPU acceleration is unavailable or memory is insufficient, CPU inference may be slower. An 8 GB laptop may work but can struggle when other applications are open; CPU-only performance and minimum requirements have not been benchmarked. Voice commands require a microphone supporting 16 kHz mono input; eye tracking also requires a webcam.

In one local test on a Ryzen 9 5900X, 32 GB RAM, and Radeon RX 7900 XTX, a simulated "open a new tab" command took about 5.0 seconds on the first run and 2.5 seconds on each of three repeated runs. This measured generated speech transcription, Qwen classification, and response synthesis, but not microphone capture, wake-word detection, actual playback, desktop actions, or eye tracking. Results will vary with the hardware, workload, and model loading state.

During a separate test, the combined sampled working set of the benchmark process and its child processes peaked at about 3.1 GiB, excluding the application UI and eye tracker. Ollama reported approximately 3.1 GiB of GPU allocation for the loaded Qwen model. Some commands use direct parsing without model inference; the GPU allocation is primarily for the loaded model rather than a new allocation per command. The measured portable folder occupied 5.67 GiB; its size can vary.

## Run

For the portable build, double-click `Jarvis.exe` inside the `Jarvis` folder. Copy the **whole folder**, including `_internal`, `runtime`, and `models`, to another 64-bit Windows 10 or 11 computer; Python and an internet connection are not needed to run it. Do not copy a personal `config.json` if you want the new computer to start with default settings.

Only one Jarvis instance can run per Windows session, including source and portable launches. If Jarvis is already running, check the system tray rather than starting it again.

When running from source, double-click `start.cmd`, or run from PowerShell in this directory:

```powershell
.\.venv\Scripts\python.exe -m jarvis.app
```

`start.cmd` uses `.venv-kokoro` instead when that separate environment exists. If running manually, use the Python executable from your Python 3.13 environment.

Click **Start listening**, say **"hey jarvis"**, then say a request when the command glow appears:

- "Open Chrome"
- "Open a new tab"
- "Open Chrome and a new tab"
- "Go to disney plus dot com"
- "Click Avengers" (on the active Chrome page; use the visible link or button label)
- "Click Library" (in the foreground Steam window)
- "Click Settings" (in another foreground application, if the text is visible)
- "Click" or "Right click this button" (with eye tracking calibrated; look at a control)
- "Right click Settings" (a visible item in the foreground application)
- "Open Avengers in a new tab" (a matching accessible link on the active Chrome page)
- "Type in hello world" (first click an editable text field; Jarvis types without confirmation)

Successful commands are silent; status remains visible. Jarvis speaks when it cannot proceed, when a choice is needed, or to confirm a speech correction. For an unclear voice command, the local model may suggest a supported action even when an action word was misheard. Check the suggestion and say "confirm" or "cancel". Suggestions can be wrong or unavailable, and Jarvis does not correct dictated text or website addresses this way. Text commands do not use speech correction.

Website commands open the spoken domain using HTTPS in Chrome, normally in a new tab. Say "dot" between domain labels. Only domains are supported, not paths, searches, ports, or other URL schemes. When speech recognition splits a domain label into multiple words, Jarvis reads the combined domain back and asks for confirmation before opening it. Chrome determines which profile handles the request.

If Jarvis hears a domain but cannot understand the action, it may ask you to repeat only the domain. Check the address it reads back and say "confirm" to open it or "cancel" to stop. If it mishears "dot" or the domain itself, repeat the full request; this recovery cannot correct every recognition error.

To use text instead, stop voice listening and press **Ctrl+Alt+Space**, choose **Text command** from the tray, or click **Text command** in the main window. Enter a supported command and use the panel to confirm or cancel when prompted. This does not start the microphone; a local AI server starts for each command. If the shortcut is already in use, Jarvis reports it and the tray and main-window buttons remain available.

For page navigation, select the configured Chrome window and its intended tab first. In text mode, press **Ctrl+Alt+Space** while Chrome is active, then enter `click Avengers` or `open Avengers`, using the actual accessible label of a visible link or button. Jarvis prefers exact labels, otherwise matching whole words within a label. If several match, choose a numbered item; items are ordered top-to-bottom, then left-to-right. A selected link or button is activated immediately. **Links and buttons can purchase, submit, or have other side effects.** Check the page and your command carefully. Jarvis rechecks the window, page, and element before activation; it reports the request, not whether the site completed it. Opening a link in a new tab sends a middle click; site and browser behavior may vary. Buttons cannot be opened this way.

Page navigation uses Windows accessibility, not screenshots or Playwright. Chrome must expose its page contents and the site must provide usable accessible links or buttons; custom controls, videos, games, hidden or off-screen items, and some sites may not work. Jarvis requests Chrome accessibility support, which may affect browser performance. If the page cannot be identified, try enabling accessibility for the tab at `chrome://accessibility`, then select the original tab and retry. The main-window or tray text-command buttons cannot capture Chrome if another window has taken focus; use the hotkey while Chrome is active. Opening the panel may briefly pause while Windows accessibility is queried.

For other foreground applications, voice commands such as **"click settings"** use Windows' local text recognition. Chrome uses this as a fallback when its accessible page is unavailable or has no matching item. Keep the application visible and in the foreground. Jarvis rechecks the text and window before clicking, but recognition can mistake text or click text that is not a button, without confirmation. It may fail with obscured or protected windows, large windows, unusual scaling, or unsupported display languages. Visual clicking requires an installed Windows OCR language and does not work from the text-command panel. Screenshots are processed locally in memory; no screenshots or recognized screen text are saved.

### Experimental eye tracking

Click **Start eye tracking** to turn on the default webcam, then follow the bright white dot with your eyes through calibration and a four-point accuracy check. The status shows average and worst errors as percentages of the screen diagonal and warns when the average exceeds 5% or the worst exceeds 10%; these are approximate indicators, not guarantees. For best results, use soft, even lighting, avoid glare, keep your head still, and recalibrate after moving. Afterward, select an application on the primary display, look at its control, and say **"click"** while voice listening is active. The small gold marker shows a smoothed estimate; the click uses recent raw samples, so its target can differ from the marker. If several nearby targets are found, choose a numbered item. Click **Stop eye tracking** to turn off the camera. Eye tracking uses [EyeTrax](https://github.com/ck-zhang/EyeTrax) (MIT) in a separate local process; camera frames are not intentionally saved or sent over the network.

Gaze tracking is approximate and experimental: lighting, glasses, head movement, and calibration can cause incorrect targets. Jarvis prefers accessible buttons, links, menu items, and tabs near the estimated point; otherwise it may offer nearby recognized text, which might not be an actionable control. It refuses unstable or stale estimates and rechecks the target before activation, but clicks a unique match without confirmation. Tracking currently supports the primary display and default camera only, and is unavailable from the text-command panel. Calibration must be repeated after restarting tracking.

To dictate using the text panel, select the field before opening it. Jarvis hides the panel and attempts to restore the original window, then rechecks the field before typing. If focus changed or Windows cannot restore it, Jarvis refuses rather than typing elsewhere.

Click **Stop listening** to stop listening and cancel pending work. Alternatively, say "hey jarvis", wait for the command glow, and say "stop listening". Closing or minimizing the window keeps Jarvis running in the system tray; use **Exit** in the tray menu to stop and quit. The window disappears immediately; the tray icon may remain briefly while the current operation finishes stopping. If no system tray is available, closing the window exits instead. The tray icon and status message indicate whether listening is enabled. The first AI request can take longer while the model loads. Speech recognition and model decisions are imperfect; repeat or simplify a request when asked.

Press **Ctrl+I** globally, even while Jarvis is minimized, and wait for the blue glow before speaking your command. No wake phrase is needed. Starting from stopped may take time while the models load; the glow appears when the microphone is ready. After the command, Jarvis remains listening for the wake phrase until you stop it. The shortcut is captured globally and unavailable to other applications while Jarvis runs.

Press **Ctrl+L** to toggle continuous listening, even while Jarvis is minimized. If stopped, this starts listening; wait for the gold glow before speaking. Give commands without a wake phrase until you press the shortcut again. Switching it off returns to wake-phrase listening; use **Stop listening** to turn the microphone off. A command already being processed or awaiting confirmation can finish after the toggle. Speech while Jarvis is speaking or processing is not queued.

A click-through, translucent glow softly pulses around the edges of every display during commands, processing, and confirmation. It is a colored overlay, not a blur of the desktop, and does not indicate actual microphone volume. In continuous mode it stays gold (`#FFC857`) while listening and turns lavender (`#E6E6FA`) while processing, even when the ordinary command glow is disabled. Outside continuous mode the command glow is blue and can be disabled in settings. Some fullscreen games, protected windows, and anti-cheat systems may hide or prevent overlays. Continuous mode can mistakenly interpret nearby conversation as commands, including dictation, so avoid leaving it enabled unattended.

## Settings

Open **Settings** from the assistant window and stop listening to edit settings. The **General** tab selects the microphone, wake phrase, one-command and continuous listening shortcuts, Kokoro voice, voice volume, overlay, and whether listening starts when Jarvis is opened. Click a shortcut field and press a combination of Ctrl, Alt, or Shift with a letter, number, Space, or function key. The shortcuts must differ; Ctrl+Alt+Space is reserved for text commands. If another application already uses a shortcut, Jarvis reports it and retains the previous shortcut; the listening buttons remain available. The ordinary command glow can be disabled, but then it cannot indicate when the single-command shortcut is ready. Choose between British and American male and female voices; the default is British George. Listening is off by default. Click **Save settings**; starting listening also saves changes. If a selected microphone is disconnected or no longer uniquely identifiable, Jarvis reports an error instead of silently switching devices. The microphone must support 16 kHz mono input. Wake phrases use lowercase English words; the speech model may not recognize every phrase. Kokoro runs locally on the CPU; stopping during synthesis waits for the current synthesis to finish but prevents subsequent playback.

Use the **Applications** tab for optional executable aliases and the Chrome path used by browser actions; installed Start menu apps are discovered automatically. Settings are stored locally in `config.json` beside the executable (or in the source directory). First launch copies `config.example.json` when no configuration exists. Each computer needs its own appropriate paths and microphone selection. The portable folder must be writable to save settings. Older `dictation_fields` settings are preserved but no longer restrict dictation.

Recognized requests, domain-recovery replies, and Jarvis's responses are appended with local timestamps to `history.log` beside the executable (or in the source directory). Dictation text is omitted from new history entries; commands recognized while a password field is selected are hidden from status and history. Responses include matching page labels and numbered choices, which may contain private information. Wake phrases, page-choice replies, and confirmation answers are not logged. Existing logs from earlier versions may still contain dictated text. The log persists until you delete it and may contain sensitive text. If the log cannot be written, listening stops and Jarvis reports an error. When sharing the portable folder, remove `history.log` if you do not want to share your history.

## Apps and dictation

Say "open", "launch", "start", or "run" followed by the app's Windows Start menu name. Jarvis looks up that exact name in Windows AppsFolder, including Store apps. If multiple apps have the same name, Jarvis refuses to guess. Some installed programs do not register there and cannot be discovered automatically.

For an optional alias, choose an executable in **Applications** and give it a lowercase spoken name. You can also edit `config.json` while the assistant is stopped:

```json
"apps": {
  "chrome": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "my game": "D:\\Games\\Example\\Game.exe"
}
```

Aliases launch the configured executable without additional arguments. Chrome must be named `chrome` for website and page actions. The new-tab action uses the existing profile and brings a Chrome window to the foreground; if Chrome is closed, say "open Chrome and a new tab" to start it.

Click inside the field so it has keyboard focus before pressing Ctrl+I. Jarvis types immediately after interpreting the command, including into password fields, without asking for confirmation. It requires Windows to expose a writable accessibility Value or Text pattern and rechecks the same field and window before typing. If Chrome does not expose an editor, enable accessibility for the tab at `chrome://accessibility` and retry. Hovering alone does not select a field.

## Privacy and safety

Audio, speech recognition, and model inference stay on this computer; audio is not intentionally saved, but requests and spoken responses may be saved in `history.log` as described above. Non-password commands can appear in the main window. Website commands cause Chrome to make normal network requests, revealing the requested domain to network providers and the destination site. Ollama runs as a child process on a loopback-only port with cloud features disabled and is stopped when the assistant stops. Other processes on this computer may be able to access that local service. Initial setup downloads software and models from the internet. Windows, installed drivers, and other software have their own privacy behavior.

The assistant never executes model-generated shell commands. It can launch installed apps and immediately type into any accessible writable focused field, **including passwords**, without confirmation. Page links are activated without confirmation and can have side effects; page buttons require confirmation. Windows accessibility metadata cannot reliably identify every sensitive field or guarantee that a control is unobscured, and another person or recording may issue voice commands. Do not leave it listening unattended or rely on it as an authentication or security boundary. Speaking secrets can expose them to people or software nearby, and other applications may save typed text. Elevated windows, some apps, browser fields, and games may not expose usable accessibility information or accept simulated input. The assistant reports sending input or requesting activation, not that the app accepted it.

## Setup on another Windows machine

Install 64-bit Python 3.13 and Python 3.12 and enable microphone permission for desktop apps. Kokoro's current dependency does not support Python 3.14; EyeTrax requires a separate Python 3.12 environment because its NumPy requirement conflicts with Kokoro. In PowerShell, from this directory:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
py -3.12 -m venv .venv-eyetrax
.\.venv-eyetrax\Scripts\python.exe -m pip install -r requirements-eyetrax.txt
if (-not (Test-Path config.json)) { Copy-Item config.example.json config.json }
New-Item -ItemType Directory -Force models, runtime
Invoke-WebRequest https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip -OutFile models\speech.zip
Expand-Archive models\speech.zip -DestinationPath models
Remove-Item models\speech.zip
```

Download the [official Ollama v0.40.22 standalone Windows archive](https://github.com/ollama/ollama/releases/download/v0.40.22/ollama-windows-amd64.zip), verify its SHA-256 is `8c07d3b7cdc20d8d5a5e129b44f2001e1bd55a06623c448ddcfa91673103f0a8`, and extract it to `runtime\ollama` so that `runtime\ollama\ollama.exe` exists. The archive is approximately 1.8 GB; the AI model is approximately 1.9 GB. Then:

```powershell
.\.venv\Scripts\python.exe -m jarvis.setup_model
.\.venv\Scripts\python.exe -m jarvis.setup_whisper
.\setup-voice.ps1
.\setup-gaze.ps1
.\.venv\Scripts\python.exe -m jarvis.app
```

Ollama may use CPU or a supported GPU depending on drivers. The faster-whisper model download is approximately 500 MB; the setup pins its revision and the portable build includes it. Speech recognition may still misrecognize names or dictation. The bundled defaults use the Qwen2.5 3B model, which has its own license; review it and third-party dependency licenses before distribution. Model files and the local environment are excluded from source control.

## Build a portable folder

After completing setup and downloading the models:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build-portable.ps1
```

The script creates `dist\Jarvis` with an executable, Python dependencies, Ollama runtime, models, and example configuration. It does not copy your personal `config.json` or `history.log`; the recipient configures their own apps and microphone. It refuses to overwrite an existing output folder. The result is several gigabytes; model and runtime sizes vary. Windows SmartScreen or antivirus software may warn about an unsigned executable. CPU speed, GPU acceleration, and driver support vary across PCs.

To build a separate copy without overwriting an existing one, use `.\build-portable.ps1 -Name Jarvis-updated`. If your Python environments are elsewhere, pass their executables with `-PythonPath` and `-GazePythonPath`. Source runs expect the EyeTrax environment at `.venv-eyetrax`. Copy your existing `config.json` and, if desired, `history.log` into the new folder to carry them over.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

To also run local AI inference tests (requires the downloaded model), set `$env:JARVIS_TEST_MODEL = "1"` before the command.
