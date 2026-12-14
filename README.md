# Jarvis

A Windows voice assistant using local speech recognition and a local language model. It can launch explicitly configured executables, open a new tab in an existing Chrome window, open Chrome and a new tab, and dictate into accessible text fields.

## Run

Double-click `start.cmd`, or run from PowerShell in this directory:

```powershell
.\.venv\Scripts\python.exe -m jarvis.app
```

Click **Start listening**, say **"hey jarvis"**, pause for "Yes?", and then say a request:

- "Open Chrome"
- "Open a new tab"
- "Open Chrome and a new tab"
- "Type hello world" (first select an approved text field; say "confirm" after the assistant repeats its understanding)

Click **Stop** to stop listening and cancel pending work. Alternatively, say "hey jarvis", wait for "Yes?", and say "stop listening". Closing the window also stops it. A status message indicates whether the microphone is active. The first AI request can take longer while the model loads. Speech recognition and model decisions are imperfect; repeat or simplify a request when asked.

## Configure apps

Edit `config.json` while the assistant is stopped. Add lowercase spoken names mapped to absolute `.exe` paths under `apps`:

```json
"apps": {
  "chrome": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "my game": "D:\\Games\\Example\\Game.exe"
}
```

Only add applications you trust. Launchers or games that need arguments, protocol URLs, administrator prompts, or custom launch sequences are not supported. The spoken app name must match the configured name. Chrome must be named `chrome`. The new-tab action uses the existing profile and brings a Chrome window to the foreground; if Chrome is closed, say "open Chrome and a new tab" to start it.

Dictation is restricted to the application and exact Windows accessibility label pairs in `dictation_fields`. The example configuration approves Chrome's `Address and search bar`; accessibility labels can vary by Chrome version and language. To approve another field, add its application to `apps`, inspect the field's accessible name with a Windows accessibility inspection tool, then add an entry such as `{"app": "my app", "label": "Search"}`. Only approve fields you have checked; matching a label alone does not guarantee a field is nonsensitive.

## Privacy and safety

Audio, transcripts, and model inference stay on this computer; audio and transcripts are not intentionally saved. Ollama runs as a child process on a loopback-only port with cloud features disabled and is stopped when the assistant stops. Other processes on this computer may be able to access that local service. Initial setup downloads software and models from the internet. Windows, installed drivers, and other software have their own privacy behavior.

The assistant never executes model-generated shell commands. It only performs the configured actions, asks for confirmation before all dictation, rejects detectable password fields, and rechecks the approved app, field, and window before typing. Unapproved fields and fields without an accessible label are refused. Windows accessibility metadata cannot reliably identify every sensitive field, and another person or a recording may be able to issue or confirm voice commands. Do not leave it listening unattended, use it for secrets, or rely on it as an authentication or security boundary. Text and field labels are spoken aloud during confirmation. Elevated windows, some apps, browser fields, and games may not expose usable accessibility information or accept simulated input. The assistant reports sending keyboard input, not that the app accepted it.

## Setup on another Windows machine

Install 64-bit Python 3.14 and enable microphone permission for desktop apps. In PowerShell, from this directory:

```powershell
python -m venv .venv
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
.\.venv\Scripts\python.exe -m jarvis.app
```

Ollama may use CPU or a supported GPU depending on drivers. The included English Vosk model is small and may misrecognize names or dictation. The bundled defaults use the Qwen2.5 3B model, which has its own license; review it before distribution. Model files and the local environment are excluded from source control.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

To also run local AI inference tests (requires the downloaded model), set `$env:JARVIS_TEST_MODEL = "1"` before the command.
