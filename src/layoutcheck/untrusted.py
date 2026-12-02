"""Make a copy of an ODF document that cannot reach outside itself when rendered.

A document may point at things that are not in its package: a picture at
``file:///…`` or ``http://…``, a linked section, a DDE source, a downloadable
font. LibreOffice follows those while converting — so rendering a file from
someone else could pull a local file into the output, or call out to a server.
Its own "block untrusted links" setting does not stop this for a file opened
from disk (tried; the linked picture still rendered).

So the links are removed before LibreOffice sees the document. Hyperlinks a
reader would have to click (``text:a``, ``draw:a``) are left alone: nothing
fetches them. Everything else that names a target outside the package loses its
``xlink:href``. For a layout check this changes nothing that matters: text
frames and their text are untouched.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from lxml import etree

from .xmlsafe import safe_fromstring

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
# Links that are only followed when a person clicks them.
_CLICK_ONLY = {
    "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}a",
    "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}a",
}
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_MAX_PART_BYTES = 64 * 1024 * 1024
_MAX_TOTAL_BYTES = 512 * 1024 * 1024


def _leaves_package(href: str) -> bool:
    href = href.strip()
    if not href or href.startswith("#"):
        return False
    if _SCHEME.match(href) or href.startswith(("/", "\\", "//")):
        return True
    # "../x" is a sibling of the document on disk; "./Object 1" is inside it.
    return ".." in Path(href.replace("\\", "/")).parts


def _strip_links(data: bytes) -> bytes:
    root = safe_fromstring(data)
    changed = False
    for element in root.iter():
        if not isinstance(element.tag, str) or element.tag in _CLICK_ONLY:
            continue
        href = element.get(_XLINK_HREF)
        if href is not None and _leaves_package(href):
            del element.attrib[_XLINK_HREF]
            changed = True
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8") if changed else data


def sealed_copy(path: Path, outdir: Path) -> Path:
    """Write ``path`` into ``outdir`` under the same name, without outside links.

    Raises ``ValueError`` for a package too large to be a real document, and
    whatever ``zipfile`` / lxml raise for one that is not a readable ODF package.
    """
    path = Path(path)
    target = Path(outdir) / path.name
    total = 0
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(target, "w") as out:
        for info in source.infolist():
            with source.open(info) as member:
                data = member.read(_MAX_PART_BYTES + 1)
            total += len(data)
            if len(data) > _MAX_PART_BYTES or total > _MAX_TOTAL_BYTES:
                raise ValueError(f"{path.name} 解開後太大,不處理")
            if info.filename.rsplit("/", 1)[-1] in ("content.xml", "styles.xml"):
                data = _strip_links(data)
            stored = info.filename == "mimetype"
            out.writestr(
                zipfile.ZipInfo(info.filename, date_time=info.date_time),
                data,
                compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED,
            )
    return target
