"""Build helper. Fetch only hash-checked, pinned upstream wheels for offline installs."""

import re
import tomllib
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "dist" / "wheelhouse"


def fetch(wheel: dict[str, str]) -> None:
    url = wheel["url"]
    name = url.rsplit("/", 1)[1]
    if not (
        name.endswith("none-any.whl")
        or re.search(r"-(cp31[1-4])-\1-(win_amd64|manylinux[^/]*_x86_64)\.whl$", name)
    ):
        return
    if not url.startswith("https://files.pythonhosted.org/") or Path(name).name != name:
        raise ValueError("invalid package source")
    path = DEST / name
    if path.exists():
        data = path.read_bytes()
    else:
        with urlopen(url, timeout=60) as response:
            data = response.read()
    if "sha256:" + sha256(data).hexdigest() != wheel["hash"]:
        raise ValueError("wheel hash mismatch")
    path.write_bytes(data)
    print(name)


if __name__ == "__main__":
    DEST.mkdir(exist_ok=True, parents=True)
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, [w for pkg in lock["package"] for w in pkg.get("wheels", [])]))
