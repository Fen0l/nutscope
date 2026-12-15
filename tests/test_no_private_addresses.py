import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

PRIVATE_ADDRESS = re.compile(
    r"\b(?:"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r")\b"
)


def repository_files() -> list[Path]:
    listing = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return [REPO / line for line in listing.stdout.splitlines() if line]


def test_no_file_contains_a_private_address():
    offenders = []
    for path in repository_files():
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if PRIVATE_ADDRESS.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{number}")

    assert offenders == []


def test_the_pattern_catches_private_ranges_and_spares_documentation_ranges():
    private = [".".join(["10", "1", "2", "3"]), ".".join(["192", "168", "0", "1"])]
    documentation = ["192.0.2.10", "198.51.100.7", "203.0.113.9"]

    assert all(PRIVATE_ADDRESS.search(address) for address in private)
    assert not any(PRIVATE_ADDRESS.search(address) for address in documentation)
