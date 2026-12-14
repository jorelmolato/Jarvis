import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

from .job import ProcessJob


class LocalServer:
    def __init__(self, root, model, stop, require_model=True):
        self.root = root
        self.model = model
        self.stop = stop
        self.process = None
        self.job = None
        self.port = None
        self.require_model = require_model

    def tags(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{self.port}/api/tags", timeout=1) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, OSError):
            return None

    def __enter__(self):
        try:
            executable = self.root / "runtime" / "ollama" / "ollama.exe"
            if not executable.is_file():
                raise RuntimeError("Local Ollama is not installed. Run the setup instructions.")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            env = os.environ.copy()
            env.pop("HTTP_PROXY", None)
            env.pop("http_proxy", None)
            env["OLLAMA_HOST"] = f"127.0.0.1:{self.port}"
            env["OLLAMA_MODELS"] = str(self.root / "models" / "ollama")
            env["OLLAMA_NO_CLOUD"] = "1"
            env["OLLAMA_KV_CACHE_DISK_SIZE"] = "0"
            self.process = subprocess.Popen(
                [str(executable), "serve"], env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.job = ProcessJob(self.process)
            tags = None
            deadline = time.monotonic() + 30
            while tags is None and not self.stop.is_set() and time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError("The local Ollama server could not start.")
                self.stop.wait(0.25)
                tags = self.tags()
            if self.stop.is_set():
                return self
            if tags is None:
                raise RuntimeError("The local Ollama server did not become ready.")
            if not isinstance(tags, dict) or not isinstance(tags.get("models"), list):
                raise RuntimeError("The service on Ollama's local port returned an invalid response.")
            names = [item.get("name") for item in tags["models"] if isinstance(item, dict)]
            if self.require_model and self.model not in names and self.model + ":latest" not in names:
                raise RuntimeError(f"Local model {self.model} is not installed. See the setup instructions.")
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        closed_job = self.job is not None
        if self.job is not None:
            self.job.close()
            self.job = None
        if self.process is not None:
            if not closed_job and self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
