"""Find LibreOffice and run one headless conversion without touching the user's profile."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

__all__ = ["find_soffice", "run_soffice_convert"]

_SOFFICE_TIMEOUT = 120

_KNOWN_LOCATIONS = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
)


def find_soffice() -> Path | None:
    """Locate the LibreOffice ``soffice`` executable, or ``None``."""
    found = shutil.which("soffice")
    if found:
        return Path(found)
    for candidate in _KNOWN_LOCATIONS:
        p = Path(candidate)
        if p.exists():
            return p
    return None


def _build_soffice_cmd(
    soffice: Path, src: Path, fmt: str, outdir: Path, profile_dir: Path
) -> list[str]:
    """Build the soffice conversion argv (pure function, so it is testable).

    Always injects ``-env:UserInstallation=<file URI>`` (single-dash env switch)
    so the headless conversion uses a private profile and never collides with a
    desktop LibreOffice instance the user may have open.
    """
    return [
        str(soffice),
        "--headless",
        f"-env:UserInstallation={profile_dir.as_uri()}",
        "--convert-to",
        fmt,
        "--outdir",
        str(outdir),
        str(src),
    ]


def run_soffice_convert(
    soffice: Path,
    src: Path,
    fmt: str,
    outdir: Path,
    timeout: int = _SOFFICE_TIMEOUT,
) -> subprocess.CompletedProcess:
    """Convert ``src`` to ``fmt`` in ``outdir`` via an isolated soffice profile.

    Creates a throwaway profile directory, passes it as
    ``-env:UserInstallation``, captures stdout/stderr and cleans the profile up.
    Raises :class:`subprocess.TimeoutExpired` on timeout (callers handle it).
    """
    profile_dir = Path(tempfile.mkdtemp(prefix="layoutcheck-soffice-profile-"))
    try:
        return subprocess.run(
            _build_soffice_cmd(soffice, src, fmt, outdir, profile_dir),
            # stdin must NOT be inherited: under an MCP/stdio host the parent's
            # stdin is an overlapped named pipe (anyio/Node create these on
            # Windows), and soffice blocks forever on it after profile init —
            # every conversion then dies at the timeout. A headless converter
            # has no business reading stdin, so hand it the null device.
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)
