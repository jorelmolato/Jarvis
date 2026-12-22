import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class Intent:
    action: str
    app: str = ""
    text: str = ""


def normalized(text):
    return " ".join(re.findall(r"\w+", text.lower()))


def dictation_request(transcript):
    match = re.fullmatch(r"\s*(?:please\s+)?(?:type|write|dictate)(?:\s+in)?\s+(.+?)\s*",
                         transcript, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    text = match.group(1).strip()
    if len(text) > 500:
        raise ValueError("Dictation must be 500 characters or fewer.")
    return text


def application_request(transcript):
    match = re.fullmatch(r"\s*(?:please\s+)?(?:open|launch|start|run)\s+(.+?)\s*",
                         transcript, re.IGNORECASE)
    if not match:
        return None
    name = match.group(1).strip()
    if "." in name or re.search(r"\bdot\b", name, re.IGNORECASE):
        return None
    return name


def website_request(transcript):
    match = re.fullmatch(r"\s*(?:please\s+)?(?:go to|navigate to|visit|open)\s+(.+?)\s*",
                         transcript.lower())
    if not match:
        return None
    address = match.group(1)
    if "." not in address and not re.search(r"\bdot\b", address):
        return None
    parts = re.split(r"\s*(?:\.|\bdot\b)\s*", address)
    if len(parts) < 2 or not re.fullmatch(r"[a-z]{2,63}", parts[-1]):
        raise ValueError("Please say a complete website domain, such as example dot com.")
    labels = []
    ambiguous = False
    for part in parts[:-1]:
        if not re.fullmatch(r"[a-z0-9]+(?:[ -][a-z0-9]+)*", part):
            raise ValueError("Please say only the website domain, without a path or extra instructions.")
        ambiguous = ambiguous or len(part.split()) > 1
        label = "".join(part.split())
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label):
            raise ValueError("The website domain is not valid.")
        labels.append(label)
    host = ".".join([*labels, parts[-1]])
    if len(host) > 253:
        raise ValueError("The website domain is too long.")
    return host, ambiguous


def page_request(transcript, app_names):
    match = re.fullmatch(
        r"\s*(?:please\s+)?(click(?:\s+on)?|open)\s+(.+?)\s*",
        transcript.lower(),
    )
    if not match:
        return None
    target = re.sub(r"\s+(?:(?:that(?:'s| is) already )?on (?:this|the) page|"
                    r"(?:that(?:'s| is) already )?on (?:my|the) screen)\s*$",
                    "", match.group(2)).strip()
    if not target or len(target) > 160:
        return None
    if match.group(1) == "open":
        if normalized(target) in {normalized(name) for name in app_names}:
            return None
        if " new " in f" {normalized(target)} " and " tab " in f" {normalized(target)} ":
            return None
    return target


def pointer_request(transcript):
    match = re.fullmatch(r"\s*(?:please\s+)?right[\s-]+click(?:\s+on)?(?:\s+(.+?))?\s*",
                         transcript, re.IGNORECASE)
    if match:
        target = (match.group(1) or "").strip().lower()
        if target in ("", "this", "this button", "this item"):
            return Intent("gaze_right_click")
        if len(target) <= 160:
            return Intent("page_right_click", text=target)
        return None
    match = re.fullmatch(r"\s*(?:please\s+)?(?:open|click)(?:\s+on)?\s+(.+?)\s+in\s+a\s+new\s+tab\s*",
                         transcript, re.IGNORECASE)
    if match and len(match.group(1)) <= 160:
        return Intent("page_new_tab", text=match.group(1).strip().lower())
    return None


def verify_transcript(intent, transcript):
    heard = " " + normalized(transcript) + " "
    if intent.action == "dictate":
        if dictation_request(transcript) != intent.text:
            raise ValueError("The dictated text was not clearly heard; please repeat the request.")
        return
    if any(phrase in heard for phrase in (" dont ", " don t ", " do not ", " never ", " cancel ", " stop ")):
        raise ValueError("The request may be cancelled or negated; please repeat it.")
    if intent.action == "launch" and not any(word in heard for word in (" open ", " launch ", " start ", " run ")):
        raise ValueError("No launch action was clearly heard.")
    if intent.action == "launch" and " " + normalized(intent.app) + " " not in heard:
        raise ValueError("The app name was not clearly heard; please repeat the request.")
    if intent.action == "new_tab" and (" tab " not in heard or " new " not in heard):
        raise ValueError("The tab request was not clearly heard; please repeat the request.")
    if intent.action == "open_chrome_tab" and (
        " chrome " not in heard or " tab " not in heard or " new " not in heard
        or not any(word in heard for word in (" open ", " launch ", " start "))
    ):
        raise ValueError("The request to open Chrome and a tab was not clearly heard.")
    if intent.action == "navigate":
        website = website_request(transcript)
        if website is None or website[0] != intent.text:
            raise ValueError("The website was not clearly heard; please repeat the request.")
    if intent.action == "page_click" and page_request(transcript, ()) != intent.text:
        raise ValueError("The page target was not clearly specified.")
    if intent.action == "gaze_click" and normalized(transcript) not in ("click", "please click"):
        raise ValueError("The gaze click was not clearly specified.")
    if intent.action in ("gaze_right_click", "page_right_click", "page_new_tab"):
        if pointer_request(transcript) != intent:
            raise ValueError("The click action or target was not clearly specified.")


def describe_suggestion(intent, transcript):
    verify_transcript(Intent("unsupported"), transcript)
    if re.search(r"\b(?:type|write|dictate)\b|\.|\bdot\b", transcript, re.IGNORECASE):
        raise ValueError("Please repeat the request without changing dictated text or a website.")
    heard = " " + normalized(transcript) + " "
    if intent.action == "gaze_click":
        return "click the control you are looking at"
    if intent.action == "page_click" and normalized(intent.text):
        if " " + normalized(intent.text) + " " in heard:
            return f"click {intent.text}"
    if intent.action == "launch" and " " + normalized(intent.app) + " " in heard:
        return f"open {intent.app}"
    if intent.action == "new_tab":
        return "open a new tab"
    if intent.action == "open_chrome_tab" and " chrome " in heard:
        return "open Chrome and a new tab"
    raise ValueError("The suggested action or target was not clearly heard; please repeat the request.")


def parse_intent(value, app_names):
    if not isinstance(value, dict) or set(value) - {"action", "app", "text"}:
        raise ValueError("The local model returned an invalid response.")
    action = value.get("action")
    app = value.get("app", "")
    text = value.get("text", "")
    if not all(isinstance(item, str) for item in (action, app, text)):
        raise ValueError("The local model returned invalid action fields.")
    if action == "launch" and app in app_names and not text:
        return Intent(action, app=app)
    if action in ("new_tab", "open_chrome_tab", "gaze_click", "unsupported", "clarify") and not app and not text:
        return Intent(action)
    if action == "page_click" and not app and text.strip() and len(text) <= 160:
        return Intent(action, text=text.strip())
    if action == "dictate" and not app and text.strip() and len(text) <= 500:
        return Intent(action, text=text.strip())
    raise ValueError("The local model returned an unsupported or incomplete action.")


def interpret(transcript, app_names, model, port):
    if normalized(transcript) in ("click", "please click"):
        return Intent("gaze_click")
    pointer = pointer_request(transcript)
    if pointer is not None:
        return pointer
    text = dictation_request(transcript)
    if text is not None:
        return Intent("dictate", text=text)
    website = website_request(transcript)
    if website is not None:
        return Intent("navigate", text=website[0])
    target = page_request(transcript, app_names)
    if target is not None:
        return Intent("page_click", text=target)
    prompt = (
        "You are a command classifier. Return only one JSON object. "
        "Use only these actions: launch, new_tab, open_chrome_tab, dictate, clarify, unsupported. "
        "Only use open_chrome_tab when the user explicitly requests both Chrome and a new tab. "
        "Only use new_tab when a new tab is requested. For launch include app. "
        "For dictate include text containing only the exact words to type. "
        "For other actions include no other fields. Never invent apps or dictated text. "
        "Configured apps: " + json.dumps(sorted(app_names)) + "."
    )
    examples = [
        ("open chrome", {"action": "launch", "app": "chrome"}),
        ("open a new tab", {"action": "new_tab"}),
        ("open chrome and a new tab", {"action": "open_chrome_tab"}),
        ("type hello world", {"action": "dictate", "text": "hello world"}),
        ("delete my files", {"action": "unsupported"}),
    ]
    return query_model(transcript, app_names, model, port, prompt, examples)


def suggest_intent(transcript, app_names, model, port):
    prompt = (
        "You interpret speech for a computer voice assistant. Speech recognition can mishear action words. "
        "Infer the most likely supported action, but use clarify if uncertain or negated and unsupported "
        "if the action is not supported. Return only one JSON object. "
        "Allowed actions: gaze_click, page_click, launch, new_tab, open_chrome_tab, clarify, unsupported. "
        "A bare click is gaze_click. For page_click include text with the item name exactly as heard. "
        "For launch include app from the configured apps. For other actions include no fields. "
        "Never invent a target, app, website, or dictated text. Do not infer dictation or websites. "
        "Configured apps: " + json.dumps(sorted(app_names)) + "."
    )
    examples = [
        ("glick", {"action": "gaze_click"}),
        ("cluck settings", {"action": "page_click", "text": "settings"}),
        ("new tap", {"action": "new_tab"}),
        ("do not click", {"action": "clarify"}),
        ("delete my files", {"action": "unsupported"}),
    ]
    return query_model(transcript, app_names, model, port, prompt, examples)


def query_model(transcript, app_names, model, port, prompt, examples):
    messages = [{"role": "system", "content": prompt}]
    for request_text, result in examples:
        messages.extend([
            {"role": "user", "content": request_text},
            {"role": "assistant", "content": json.dumps(result)},
        ])
    messages.append({"role": "user", "content": transcript})
    body = json.dumps({
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": 180},
        "messages": messages,
    }).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/chat", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=120) as response:
            data = json.load(response)
        content = data["message"]["content"]
        return parse_intent(json.loads(content), app_names)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"The local AI service returned HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Cannot reach local Ollama. Start Ollama and install the configured model.") from exc
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The local model returned an unreadable response.") from exc
