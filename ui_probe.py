"""Build the edition's headless relay from the same sealed source as the application."""
from pathlib import Path
import base64
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import wave
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe(command):
    def check(samples, allowed):
        stream = io.BytesIO()
        with wave.open(stream, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(samples * 2))
        data = base64.b64encode(stream.getvalue()).decode("ascii")
        content = [{"type": "image_url", "image_url": {"url": "https://example.org/a.jpg"}},
                   {"type": "input_audio", "input_audio": {"format": "wav", "data": data}},
                   {"type": "text", "text": "test"}]
        request = {"model": "gpt-6.3-astra", "messages": [{"role": "user", "content": content}]}
        result = subprocess.run([*command, "check-media"], input=json.dumps(request).encode(),
                                capture_output=True, timeout=120)
        if allowed:
            if result.returncode or json.loads(result.stdout) != {
                    "parts": ["input_image", "input_audio", "input_text"], "completion": True}:
                raise RuntimeError("Packaged relay rejected a complete 600-second clip")
        elif result.returncode == 0 or b"invalid media" not in result.stderr:
            raise RuntimeError("Missing audio duration fence")
    check(9600000, True)
    check(9600001, False)


