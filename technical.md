# How Jarvis works

Jarvis is a local Windows assistant with three separate AI-related components:

1. **Vosk** detects the wake phrase and speech endpoints; **faster-whisper** transcribes commands and spoken replies.
2. **Qwen 2.5 3B**, served by Ollama, classifies commands that are not handled by a direct parser.
3. **Kokoro** converts Jarvis's responses into speech.

Qwen does not directly control the computer. It suggests one of a small number of actions; Python code checks the suggestion and calls a predefined function.

```text
Voice -> Vosk / faster-whisper --+
                  +-> Command text -> Direct parsers or Qwen -> Validation -> Windows action
Text -------------+                                             |
                                                                +-> UI response / Kokoro voice
```

The code starts at [jarvis_entry.py](jarvis_entry.py), with the main assistant loop in [jarvis/app.py](jarvis/app.py).

## 1. Starting Jarvis

The PySide6 desktop interface loads settings such as the wake phrase, microphone, voice, and optional application aliases. Settings are stored in `config.json` beside the executable or, when running from source, in the repository directory. The system tray normally keeps Jarvis running when its window is closed or minimized.

There are two input paths:

- **Voice:** Start listening, say the wake phrase, then speak a request.
- **Text:** Stop voice listening and use the command panel, opened with Ctrl+Alt+Space, the tray, or the main window.

The configurable global listening shortcut (Ctrl+I by default) starts listening if needed, bypasses the wake phrase, and displays the command glow when ready. After the command, wake-phrase listening continues until stopped.

The separate configurable continuous shortcut (Ctrl+L by default) starts or toggles continuous mode. Continuous mode listens for successive commands without a wake phrase, with a gold overlay while listening and lavender while processing; its indicator remains enabled even if the ordinary overlay is disabled. Toggling off discards a pending continuous utterance and returns to wake-phrase listening. A command already being processed or awaiting confirmation can finish, and speech is not collected while Jarvis processes or speaks.

Text mode does not start the microphone. The UI prevents starting a text command while voice listening is active.

## 2. Voice: audio becomes text

When voice listening starts, the worker loads Kokoro, starts its own local Ollama server, selects the microphone, and loads the Vosk and faster-whisper models. The microphone stream uses 16 kHz, mono, 16-bit audio. Audio samples are queued while Jarvis is listening, rather than being saved to an audio file.

Vosk first listens with a limited grammar containing the configured wake phrase. When it recognizes that phrase, Jarvis displays the command phase and listens for a request without speaking. The shortcut bypasses this wake step. Vosk detects an utterance endpoint and faster-whisper transcribes the audio on the CPU, with voice activity detection to filter silence:

```text
You say:       "open chrome"
Whisper returns: "open chrome"
```

Whisper produces text; it does not choose an action. A recognition error happens before the command parser or Qwen sees the request. The main window's **Last heard** display shows the recognized command.

See [jarvis/audio.py](jarvis/audio.py) and `Assistant.run` in [jarvis/app.py](jarvis/app.py).

## 3. Text: bypassing speech recognition

The text panel sends your typed command into the same assistant loop, without using Vosk or the microphone. `TextSpeech` supplies the command and later answers to prompts through an adapter that looks like the voice input interface.

When the panel opens, Jarvis attempts to capture the currently focused dictation field and the active Chrome page *before* the panel takes focus. These snapshots are used only if the eventual command needs them. For page navigation, select Chrome first and open the panel with Ctrl+Alt+Space.

Each text command starts a local Ollama server, runs one command through the shared loop, and then shuts the server down. This happens even when a direct parser handles the command without querying Qwen. See [jarvis/text_commands.py](jarvis/text_commands.py) and `MainWindow.open_command_panel` in [jarvis/ui.py](jarvis/ui.py).

## 4. Direct parsing comes before the LLM

Before invoking Qwen, Jarvis tries deterministic matching and parsing:

1. **Installed applications** are matched by exact normalized name against Windows AppsFolder. A duplicate name is rejected.
2. **Dictation requests**, such as `type in hello world`, are parsed directly and preserve the requested text.
3. **Website requests**, such as `go to disney plus dot com`, `visit wikipedia.org`, or `open example.com`. Python extracts and validates the domain; Qwen does not choose it.
4. **Page-item requests**, such as `click up` or `open avengers`. Python extracts a target label for a link or button on the active Chrome page. Website parsing takes precedence. An exact configured application name, such as `open chrome`, and new-tab requests are left for the model instead.

Website requests accept domains, not paths, searches, ports, or arbitrary URL schemes. If spoken words inside a domain label were joined, Jarvis asks you to confirm the resulting domain. If an unclear command appears to contain a domain, Jarvis may ask for the domain again and requires confirmation for the recovered address.

Page-item parsing is deliberately narrow: `play movie up` is not a supported page-item phrase. Use the actual accessible label with `click` or `open`; activating a movie title does not necessarily start playback.

## 5. How Qwen classifies other commands

If direct matching and parsing do not handle the request, Jarvis sends Qwen a small, purpose-built conversation through Ollama's local `/api/chat` endpoint. The system instruction tells it to return one JSON object, choose from a fixed action list, use configured application names, and not invent dictated text.

The request includes:

- The system instruction and configured **application names**.
- Example commands paired with expected JSON responses.
- The current command as the last user message.

For `open chrome`, the conversation is conceptually:

```text
System:    You are a command classifier. Return only JSON.
           Allowed actions: launch, new_tab, open_chrome_tab,
                            dictate, clarify, unsupported.
           Configured apps: ["chrome"]

User:      open chrome
Assistant: {"action": "launch", "app": "chrome"}

User:      open a new tab
Assistant: {"action": "new_tab"}

User:      type hello world
Assistant: {"action": "dictate", "text": "hello world"}

User:      open chrome
```

The actual request also includes examples for opening Chrome with a new tab and an unsupported action. Jarvis requests JSON output, sets temperature to `0`, limits the model's response length, and disables streaming. These settings encourage consistent classification but do not guarantee it.

A possible model response is:

```json
{"action": "launch", "app": "chrome"}
```

Other permitted responses include `{"action": "new_tab"}`, `{"action": "dictate", "text": "hello world"}`, and `{"action": "unsupported"}`.

The classifier does **not** automatically receive a screenshot, page contents, open tabs, file contents, or the full conversation history. The history log is not fed back as conversational memory. Page labels are inspected locally by the browser-action code, not sent to Qwen as instructions.

## 6. Validating the interpretation

Jarvis does not trust the model's JSON merely because it was generated. `parse_intent` checks that the response is an object containing only allowed fields, that the action is supported, and that its fields are valid. Model-proposed launches must name a configured alias; directly matched launches use a Windows AppsFolder item. Dictation must have nonempty text within the allowed length.

`verify_transcript` then checks the proposed action against the original text. For example, a launch needs a recognized action word and the configured app name; a new-tab request needs both `new` and `tab`; and dictation needs a typing word plus the proposed text. Certain detectable negations and cancellation words are rejected. Direct website and page-item intents are also checked against the transcript.

For a voice command that is unsupported, unclear, or fails these checks, Jarvis can make a separate Qwen request with instructions and examples for interpreting misheard action words. A proposed click, launch, or tab action can be offered as a suggestion. The user must confirm it before dispatch, and normal target selection still applies. Page and app targets must appear in the original transcript; dictated text and website addresses are never recovered this way. Detectable negated or cancelled requests are rejected. Text commands do not offer speech corrections. The model can still fail to recognize a request or propose the wrong action; confirmation is not proof of intent.

These are safeguards, not perfect natural-language understanding. Jarvis may reject reasonable wording, misunderstand speech, or report that an action is unsupported.

## 7. Executing predefined actions

Once an intent passes validation, the assistant loop dispatches it to predefined functions. Qwen does not generate a shell command for Jarvis to execute.

### Launching an application

Jarvis matches exact spoken names against the Windows AppsFolder and invokes the matching shell item, including Store applications. Duplicate names are not guessed. Configured aliases such as `chrome` instead use the configured `.exe` path.

### Opening a Chrome tab or website

For a new tab, Jarvis locates a window belonging to the configured Chrome executable, brings it to the foreground, rechecks the foreground window, and sends Ctrl+T using Windows keyboard input. The combined Chrome-and-new-tab action can launch Chrome first.

For an approved website request, Jarvis starts the configured Chrome executable with an HTTPS address as an argument, without invoking a shell. Chrome determines the profile and window that handle it. The site and network providers see normal browser network traffic.

See [jarvis/windows.py](jarvis/windows.py).

### Activating an item on a Chrome page

Page navigation uses Windows UI Automation, not screenshots, visual AI, or Playwright. Jarvis checks the foreground window against the configured Chrome executable, requests accessibility support, and captures an identifiable document. It then searches that document for visible, enabled link and button controls with usable accessible names and an Invoke pattern.

For example:

```text
Command:       click up
Target label:  up
Search:        accessible links and buttons on the captured Chrome page
```

Names are normalized for matching. Exact matches take precedence over labels containing the requested whole words. Multiple matches are listed in top-to-bottom, then left-to-right order, and Jarvis asks you to choose a number; more than ten requires a more specific request.

A link or button is activated without further confirmation after any necessary choice. **Either can purchase, submit, or have other side effects.** Before invoking, Jarvis rechecks the window, process, document, element identity, name, type, visibility, enabled state, and position. It reports that activation was requested, not that the website completed the action. Named items can also be right-clicked, and a matched link can be middle-clicked to request opening it in a new tab; this does not guarantee how a site or browser handles the click.

In text mode the Chrome page must be captured before the panel takes focus. If capture fails, close the panel, select Chrome and the intended tab, then reopen the panel. Sites with inaccessible or custom controls may not work. Visibility metadata does not guarantee that an element is unobscured. See [jarvis/browser.py](jarvis/browser.py) and the `page_click` branch in [jarvis/app.py](jarvis/app.py).

For foreground applications other than configured Chrome, voice clicks use local Windows OCR. Chrome also uses OCR as a fallback when its accessible page is unavailable or contains no matching item. Jarvis matches recognized words and checks the window and recognized text again before sending a left or right mouse click without confirmation. Text recognition cannot establish whether a label is an actionable control, and other windows or display scaling can interfere. This path does not support the text-command panel or opening links in a new tab. Screen images and recognized text remain in memory. See [jarvis/visual.py](jarvis/visual.py).

Experimental gaze clicks use EyeTrax 0.4.0 with the default camera and primary display after explicit activation and nine-point calibration. Four additional points measure median gaze estimates against known targets; the status reports average and worst error as percentages of the screen diagonal and warns above the thresholds in the README. EyeTrax runs in a separate Python 3.12 process because its NumPy requirement conflicts with Kokoro. The display marker uses an adaptive filter, while clicks use recent raw samples at the end of the spoken utterance and require stability. Jarvis prefers nearby accessible invokable controls, otherwise nearby OCR words; multiple candidates require a numbered choice. Gaze clicks recheck the target and window but do not require confirmation. Camera frames remain in memory; the portable distribution includes the model, tracker runtime, and dependency notices. See [jarvis/gaze.py](jarvis/gaze.py), [eyetrax_worker.py](eyetrax_worker.py), and [jarvis/gaze_target.py](jarvis/gaze_target.py).

### Typing into a focused field

Dictation has additional checks:

1. Jarvis identifies the focused control and requires an enabled, writable Windows accessibility Value or Text pattern.
2. It remembers the window and field identity. Password and unlabeled fields are allowed.
3. Without confirmation, it rechecks the focused field and window, then sends Unicode keyboard input through Windows.

In text mode, select the target field before opening the panel. Jarvis hides the panel and attempts to restore the original window; it refuses to type if focus changed. The report means input was sent, not necessarily accepted by the application.

## 8. Responses, phases, and cancellation

In voice mode, Jarvis speaks errors, requests for disambiguation, and confirmations of speech corrections; successful actions are silent. Kokoro synthesizes the spoken responses locally using the selected voice and volume. Kokoro is the speaker, not the speech recognizer or command interpreter. In text mode, responses, choices, and confirmations appear in the command panel.

The UI receives status and phase events from the worker. The animated waveform is decorative and does not reflect microphone activity. A pulsing, click-through translucent edge glow on each display indicates phases such as command, processing, and confirmation. The ordinary blue glow is optional; the continuous-mode gold/lavender indicator remains enabled. The glow does not blur desktop contents or show microphone volume. Stopping sets a shared event checked during listening and before actions, although an operation already in progress may take time to finish.

See [jarvis/voice.py](jarvis/voice.py), [jarvis/ui.py](jarvis/ui.py), and [jarvis/overlay.py](jarvis/overlay.py).

## 9. Where processing and data live

Ollama is started as an app-owned process bound to a loopback address, with cloud features disabled. Jarvis checks that the configured model is available and closes its owned server when the session or text command ends. Other local processes may still be able to access the loopback service. See [jarvis/server.py](jarvis/server.py).

Recognized and typed requests, domain-recovery replies, and assistant responses are appended to `history.log` beside the executable or in the source directory. Dictation text is omitted from new history entries and password-field commands are hidden in status output. Older logs may still contain dictated text. Responses can include page labels and numbered choices. Wake phrases, page-choice replies, and confirmation answers are not normally recorded. The log persists until deleted and may contain sensitive text.

Audio is not intentionally saved, but local processing is not a complete security boundary. Other software on the computer has its own access and privacy behavior, and opening websites creates external network requests.

## Current limitations

- Jarvis is a constrained command assistant, not a general computer-using agent. It does not reason over screenshots or navigate arbitrary applications.
- It cannot run arbitrary terminal commands. App discovery requires an entry in Windows AppsFolder or a configured alias.
- Chrome page actions require exposed, named accessible links or buttons. They do not automatically carry out multi-step tasks such as choosing a movie and then pressing Play.
- Each command is classified independently; the history log is not conversational memory.
- Voice recognition errors happen before the model or direct parser sees the command.
- Dictation has no confirmation and includes password fields. Do not leave voice listening unattended; speaking secrets can expose them to people or other software.

In short: **Vosk and faster-whisper hear, direct parsers or Qwen interpret, Python verifies and acts, and Kokoro speaks.**
