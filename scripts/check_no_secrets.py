"""Reject accidentally tracked credential files and private key blocks."""
from pathlib import Path
import subprocess
import sys


def forbidden_paths(root: Path, tracked: list[str]) -> list[str]:
    found = []
    private_key_header = b"-----BEGIN " + b"PRIVATE KEY-----"
    for relative in tracked:
        normalized = relative.replace("\\", "/")
        name = Path(normalized).name
        if (name == ".env" or (name.startswith(".env.") and name != ".env.example")
                or name == "secrets.h"):
            found.append(relative)
            continue
        path = root / relative
        try:
            if private_key_header in path.read_bytes():
                found.append(relative)
        except (OSError, IsADirectoryError):
            continue
    return found


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    tracked = [item.decode("utf-8", "replace") for item in result.stdout.split(b"\0") if item]
    found = forbidden_paths(root, tracked)
    if found:
        print("Secret guard failed:")
        for item in found:
            print(item)
        return 1
    print("Secret guard passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
