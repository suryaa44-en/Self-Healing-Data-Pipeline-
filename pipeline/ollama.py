"""Talk to Ollama, a free program that runs an AI model on this computer.

Nothing is sent to the internet. If Ollama is not running, it is started and stopped again afterwards.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import requests


def is_running(address):
    try:
        return requests.get(address + "/api/version", timeout=2).ok
    except requests.RequestException:
        return False


def start(settings):
    """Start Ollama without a window. Returns the program, or None if it is not installed or does not start."""
    program = settings["program"]
    if not Path(program).exists():
        program = shutil.which("ollama")          # installed the normal way
        if program is None:
            return None
    environment = dict(os.environ)
    if Path(settings["models_dir"]).exists():
        environment["OLLAMA_MODELS"] = settings["models_dir"]
    environment["OLLAMA_HOST"] = settings["address"]
    process = subprocess.Popen([program, "serve"], env=environment, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(30):
        if is_running(settings["address"]):
            return process
        time.sleep(1)
    process.terminate()
    return None


def ask(prompt, answer_format, settings):
    """Send a prompt and return the answer as a dictionary, or None if the AI could not answer.

    answer_format: a JSON schema. Ollama forces the model to answer in exactly this form.
    """
    started = None
    if not is_running(settings["address"]):
        started = start(settings)
        if started is None:
            print("Ollama is not available.")
            return None
    try:
        reply = requests.post(settings["address"] + "/api/chat", timeout=settings["timeout_seconds"], json={
            "model": settings["model"],
            "messages": [{"role": "user", "content": prompt}],
            "format": answer_format,
            "stream": False,
            "think": False,
            "keep_alive": 0,                      # free the graphics card memory straight after the answer
            "options": {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 2000}})   # same data -> same answer
        reply.raise_for_status()
        return json.loads(reply.json()["message"]["content"])
    except (requests.RequestException, ValueError, KeyError) as error:
        print(f"Ollama could not answer: {error}")
        return None
    finally:
        if started is not None:
            started.terminate()
