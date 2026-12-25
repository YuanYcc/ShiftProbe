"""One-command local setup for the ZIP. All model calls are strictly Mock."""

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    if sys.version_info < (3, 11):  # noqa: UP036 - launcher runs before installation
        print("Python 3.11+ is required.", file=sys.stderr)
        return 2
    home = Path(__file__).resolve().parent
    os.chdir(home)
    os.environ["PYTHONUTF8"] = "1"
    offline = (home / "wheelhouse").is_dir()
    env = home / ".venv-demo"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True)
    install = [str(python), "-m", "pip", "--disable-pip-version-check", "install"]
    if offline:
        print("Offline setup from bundled wheels.", flush=True)
        install += [
            "--no-index",
            "--no-cache-dir",
            "--find-links",
            "wheelhouse",
            "shiftprobe==0.0.1",
        ]
    else:
        print("Source package setup via pip. Dependency download may require internet.", flush=True)
        install.append(".")
    subprocess.run(install, check=True)
    subprocess.run([str(python), "-m", "shiftprobe", "validate"], check=True)
    return subprocess.run([str(python), "-m", "shiftprobe", "demo"], check=False).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
