import os
import subprocess
import threading

from .app import load_config, ROOT
from .server import LocalServer


def main():
    config, _ = load_config()
    model = config["ollama_model"]
    with LocalServer(ROOT, model, threading.Event(), require_model=False) as server:
        env = os.environ.copy()
        env.pop("HTTP_PROXY", None)
        env.pop("http_proxy", None)
        env["OLLAMA_HOST"] = f"127.0.0.1:{server.port}"
        env["OLLAMA_NO_CLOUD"] = "1"
        executable = ROOT / "runtime" / "ollama" / "ollama.exe"
        subprocess.run([str(executable), "pull", model], env=env, check=True)
    print(f"Installed local model: {model}")


if __name__ == "__main__":
    main()
