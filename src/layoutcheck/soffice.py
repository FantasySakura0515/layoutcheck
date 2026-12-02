"""Find LibreOffice and run one headless conversion without touching the user's profile."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .untrusted import sealed_copy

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


# Belt and braces for a profile that only ever opens other people's files: no
# macros, no link updates. This is NOT what keeps a document from reaching
# outside itself — see :mod:`layoutcheck.untrusted`, which is tested to.
_PROFILE_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
</oor:items>
"""


def _seed_profile(profile_dir: Path) -> None:
    user = profile_dir / "user"
    user.mkdir(parents=True, exist_ok=True)
    (user / "registrymodifications.xcu").write_text(_PROFILE_SETTINGS, encoding="utf-8")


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
        # Absolute, so a file named like an option ("-env:…", "--accept=…") is
        # always read as a path.
        str(Path(src).resolve()),
    ]


def run_soffice_convert(
    soffice: Path,
    src: Path,
    fmt: str,
    outdir: Path,
    timeout: int = _SOFFICE_TIMEOUT,
    *,
    trusted: bool = False,
) -> subprocess.CompletedProcess:
    """Convert ``src`` to ``fmt`` in ``outdir`` via an isolated soffice profile.

    Creates a throwaway profile directory, passes it as
    ``-env:UserInstallation``, captures stdout/stderr and cleans the profile up.
    The source is converted from a copy with its outside links removed
    (:func:`layoutcheck.untrusted.sealed_copy`), so rendering someone else's
    file cannot read local files or call out. Only ODF packages can be sealed;
    anything else raises ``ValueError`` / ``zipfile.BadZipFile`` — whatever its
    file name says. Pass ``trusted=True`` to convert a file you made yourself
    (any format LibreOffice reads) as it is. Raises
    :class:`subprocess.TimeoutExpired` on timeout.
    """
    profile_dir = Path(tempfile.mkdtemp(prefix="layoutcheck-soffice-profile-"))
    sealed_dir: Path | None = None
    try:
        _seed_profile(profile_dir)
        if not trusted:
            # Same file name, so the output is named as the caller expects.
            sealed_dir = Path(tempfile.mkdtemp(prefix="layoutcheck-sealed-"))
            src = sealed_copy(Path(src), sealed_dir)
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
        if sealed_dir is not None:
            shutil.rmtree(sealed_dir, ignore_errors=True)
