"""Make a copy of an ODF document that cannot reach outside itself when rendered.

A document may point at things that are not in its package: a picture at
``file:///…`` or ``http://…``, a linked section, a DDE source, a downloadable
font. LibreOffice follows those while converting — so rendering a file from
someone else could pull a local file into the output, or call out to a server.
Its own "block untrusted links" setting does not stop this for a file opened
from disk (tried; the linked picture still rendered).

So the copy keeps only what points back into the package. Any attribute that
names something to load (``xlink:href``, ``*-url``, ``form:image-data``…) is
kept only when its target is a member of the package; DDE connections are
removed; formulas that call the web or read another file lose the formula and
keep their stored value; link refresh on load is switched off. Hyperlinks a
reader would have to click (``text:a``, ``draw:a``) are left alone: nothing
fetches them. For a layout check this changes nothing that matters — text
frames and their text are untouched.

This closes the ways a document asks LibreOffice to fetch something that we know
of. It is not a sandbox: to render files from strangers on a machine that holds
secrets, also run the process without network or access to those files.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from typing import Set
from urllib.parse import unquote

from lxml import etree

from .xmlsafe import safe_fromstring

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_CONFIG = "urn:oasis:names:tc:opendocument:xmlns:config:1.0"
# Links that are only followed when a person clicks them.
_CLICK_ONLY = {
    f"{{{_TEXT}}}a",
    "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}a",
}
# Elements whose whole purpose is to pull data from another program or file.
_DDE = {
    f"{{{_TEXT}}}dde-connection-decls",
    f"{{{_TEXT}}}dde-connection-decl",
    f"{{{_TEXT}}}dde-connection",
    f"{{{_OFFICE}}}dde-source",
    f"{{{_TABLE}}}dde-links",
    f"{{{_TABLE}}}dde-link",
}
_FORMULA = f"{{{_TABLE}}}formula"
# A formula that reaches out: web and DDE functions, or a reference into another
# file ('file:///…'#Sheet.A1). The cell keeps its stored value without it.
_OUTSIDE_FORMULA = re.compile(r"WEBSERVICE|FILTERXML|\bDDE\s*\(|'[^']*'\s*#|://", re.IGNORECASE)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_ODF_MIMETYPE_PREFIX = b"application/vnd.oasis.opendocument"
_MAX_PART_BYTES = 64 * 1024 * 1024
_MAX_TOTAL_BYTES = 512 * 1024 * 1024


def _is_target_attribute(name: str) -> bool:
    """Attributes that name something to load: any ``href``, ``*-url``, ``image-data``…"""
    local = name.rsplit("}", 1)[-1].lower()
    return local in ("href", "url", "src", "image-data") or local.endswith(("-url", "-uri"))


def _stays_inside(value: str, base: str, members: Set[str]) -> bool:
    """Whether ``value`` names something that is actually in the package.

    An allowlist, not a search for bad patterns: the target is decoded,
    resolved against the part it appears in, and kept only when the package has
    a member there. Anything LibreOffice might read differently from this code
    (odd escapes, schemes, absolute or parent paths) simply names no member.
    """
    value = value.strip()
    if not value or value.startswith("#"):
        return True  # empty, or a place inside this same part
    for _ in range(3):  # %252e%252e → %2e%2e → ..
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    value = value.replace("\\", "/").split("#", 1)[0]
    if _SCHEME.match(value) or value.startswith("/"):
        return False
    resolved = posixpath.normpath(posixpath.join(base, value))
    if resolved in (".", "") or resolved.startswith(".."):
        return False
    return resolved in members or any(m.startswith(resolved + "/") for m in members)


def _seal_xml(data: bytes, base: str, members: Set[str]) -> bytes:
    root = safe_fromstring(data)
    changed = False
    for element in list(root.iter()):
        if not isinstance(element.tag, str):
            continue
        if element.tag in _DDE:
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
                changed = True
            continue
        if element.get(_FORMULA) and _OUTSIDE_FORMULA.search(element.get(_FORMULA)):
            del element.attrib[_FORMULA]
            changed = True
        if element.tag in _CLICK_ONLY:
            continue
        for name, value in list(element.attrib.items()):
            if _is_target_attribute(name) and not _stays_inside(value, base, members):
                del element.attrib[name]
                changed = True
        # settings.xml: never refresh links on load.
        if (
            element.tag == f"{{{_CONFIG}}}config-item"
            and element.get(f"{{{_CONFIG}}}name") == "LinkUpdateMode"
            and (element.text or "").strip() != "0"
        ):
            element.text = "0"
            changed = True
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8") if changed else data


def sealed_copy(path: Path, outdir: Path) -> Path:
    """Write ``path`` into ``outdir`` under the same name, without outside links.

    Raises ``ValueError`` for a file that is not an ODF package or is too large
    to be a real document, and ``zipfile.BadZipFile`` for one that is not a zip.
    """
    path = Path(path)
    target = Path(outdir) / path.name
    total = 0
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(target, "w") as out:
        # Decided by what the file is, not what it is called: LibreOffice sniffs
        # content too, and a .docx renamed to .odp would be opened as a .docx
        # with its own (unstripped) external relationships.
        try:
            with source.open("mimetype") as member:
                kind = member.read(256)
        except KeyError:
            kind = b""
        if not kind.startswith(_ODF_MIMETYPE_PREFIX):
            raise ValueError(f"{path.name} 不是 ODF 文件,不處理")
        members = {info.filename for info in source.infolist()}
        for info in source.infolist():
            with source.open(info) as member:
                data = member.read(_MAX_PART_BYTES + 1)
            total += len(data)
            if len(data) > _MAX_PART_BYTES or total > _MAX_TOTAL_BYTES:
                raise ValueError(f"{path.name} 解開後太大,不處理")
            if info.filename.lower().endswith(".xml"):
                try:
                    data = _seal_xml(data, posixpath.dirname(info.filename), members)
                except etree.XMLSyntaxError:
                    # Not XML LibreOffice can load either; a broken content.xml
                    # simply fails the conversion.
                    pass
            stored = info.filename == "mimetype"
            out.writestr(
                zipfile.ZipInfo(info.filename, date_time=info.date_time),
                data,
                compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED,
            )
    return target
