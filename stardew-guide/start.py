"""Start Stardew Guide with the local Python and Java runtimes."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
HOST = "127.0.0.1"
PORT = "8000"


def find_python():
    if sys.version_info[:2] == (3, 12):
        return sys.executable

    commands = [
        ["py", "-3.12", "-c", "import sys; print(sys.executable)"],
        ["python3.12", "-c", "import sys; print(sys.executable)"],
        ["uv", "python", "find", "--no-python-downloads", "3.12"],
    ]
    for command in commands:
        if shutil.which(command[0]):
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode == 0:
                return result.stdout.strip()
    raise RuntimeError("Install 64-bit Python 3.12 and run this command again.")


def find_java():
    executable = "java.exe" if os.name == "nt" else "java"
    home = os.environ.get("JAVA_HOME")
    on_path = shutil.which(executable)
    candidates = []
    if home:
        candidates.append(Path(home))
    if on_path:
        candidates.append(Path(on_path).resolve().parents[1])
    for candidate in list(candidates):
        candidates.extend(sorted(candidate.parent.glob("jdk-21*"), reverse=True))
        candidates.append(candidate.parent / "jdk21")

    for candidate in dict.fromkeys(candidates):
        java = candidate / "bin" / executable
        if java.is_file():
            result = subprocess.run([str(java), "-version"], capture_output=True, text=True)
            if result.returncode == 0 and re.search(r'version "21(?:[."]|$)', result.stderr):
                return candidate
    raise RuntimeError("Install JDK 21 and set JAVA_HOME to its installation folder.")


def prepare_python():
    python = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        subprocess.run([find_python(), "-m", "venv", str(VENV)], check=True)

    lock = ROOT / "requirements.lock.txt"
    fingerprint = hashlib.sha256(lock.read_bytes()).hexdigest()
    installed = VENV / "requirements.sha256"
    if not installed.exists() or installed.read_text(encoding="ascii") != fingerprint:
        print("Installing Python dependencies...", flush=True)
        uv = shutil.which("uv")
        installer = [uv, "pip", "install", "--quiet", "--python", str(python)] if uv else [
            str(python), "-m", "pip", "install", "--disable-pip-version-check",
        ]
        subprocess.run([*installer, "--no-deps", "-r", str(lock)], check=True)
        installed.write_text(fingerprint, encoding="ascii")
    return str(python)


def main():
    java = find_java()
    env = os.environ.copy()
    env["JAVA_HOME"] = str(java)
    env["PATH"] = str(java / "bin") + os.pathsep + env.get("PATH", "")
    os.chdir(ROOT)
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("The built frontend is missing. Use the complete project folder.")
    python = prepare_python()
    subprocess.run([python, "-m", "pipeline.build_index"], env=env, check=True)
    print(f"Stardew Guide is at http://localhost:{PORT} (Ctrl+C to stop).", flush=True)
    return subprocess.call([python, "-m", "uvicorn", "backend.app.main:app", "--host", HOST, "--port", PORT], env=env)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
