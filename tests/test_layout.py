"""Tests for the rendered 跑版 check.

The matching rules are pinned on synthetic geometry (no LibreOffice): which
frame a rendered line belongs to, and when it counts as outside. The end-to-end
cases render real files through LibreOffice and skip themselves without it.
"""

import shutil
import zipfile
from pathlib import Path

import pytest
from lxml import etree

from layoutcheck import LayoutFinding, check_layout, find_soffice, run_soffice_convert
from layoutcheck import layout as lc
from layoutcheck.cli import main

DATA = Path(__file__).parent / "data"

needs_soffice = pytest.mark.skipif(find_soffice() is None, reason="LibreOffice not installed")


@pytest.fixture
def deck(tmp_path):
    """A clean three-slide deck (a copy, so a test may rewrite it)."""
    return Path(shutil.copy(DATA / "deck.odp", tmp_path / "p.odp"))


@pytest.fixture
def text_doc(tmp_path):
    return Path(shutil.copy(DATA / "doc.odt", tmp_path / "t.odt"))


def _frame(text, x, y, w, h):
    return lc._Frame(lc._Box(x, y, w, h), lc._key(text), lc._excerpt(text))


def _line(text, x, y, w, h=0.6):
    return lc._Line(lc._Box(x, y, w, h), text, lc._key(text))


# -- which frame a line came from ---------------------------------------------


def test_wrapped_tail_stays_with_the_frame_it_spilled_from():
    # "17 輸出順序" wraps onto three lines; the last two sit nearer the frame
    # below. Nearest-frame matching handed them to "4 輸出順序".
    frames = [_frame("17 輸出順序", 20, 5, 3, 0.6), _frame("4 輸出順序", 10, 8.2, 13, 0.6)]
    lines = [
        _line("17", 20, 5, 1),
        _line("輸出", 20, 6.2, 1.5),
        _line("順序", 20, 7.4, 1.5),
        _line("4 輸出順序", 10, 8.2, 4),
    ]
    assert lc._assign(frames, lines) == [0, 0, 0, 1]


def test_a_line_outside_every_column_is_left_unmatched():
    # The page number "2" is a substring of the agenda's "02", but sits to the
    # right of it. It came from the master page, not the agenda.
    frames = [_frame("01 樹的基本概念 02 二元樹", 3, 4.85, 22, 9.45)]
    assert lc._assign(frames, [_line("2", 26.25, 14.76, 0.25)]) == [None]


# -- when a line counts as outside ----------------------------------------------


def test_a_label_grazing_its_tight_frame_is_not_overflow():
    # A one-line badge in a frame sized to its glyphs: the line box pokes out by
    # a few millimetres, but its centre is inside.
    frame = lc._Box(1.93, 5.97, 0.86, 0.48)
    line = lc._Box(2.23, 6.09, 0.27, 0.67)
    assert lc._frame_overshoot(line, frame) == (0.0, "")


def test_a_wrapped_line_below_the_frame_is_overflow():
    frame = lc._Box(3, 7, 4.7, 0.55)
    line = lc._Box(3.2, 7.6, 1.5, 0.6)
    overshoot, edge = lc._frame_overshoot(line, frame)
    assert edge == "bottom"
    assert overshoot == pytest.approx(0.65)


def test_overflow_names_the_text_it_lands_on():
    frames = [_frame("標題很長很長", 1, 1, 10, 1), _frame("內文", 1, 2.2, 10, 1)]
    lines = [_line("標題很長", 1, 1.1, 8), _line("很長", 1, 2.3, 3), _line("內文", 4, 2.3, 2)]
    findings = lc._slide_findings(3, frames, lines, 28, 15.75)
    assert len(findings) == 1
    assert findings[0].kind == "frame"
    assert findings[0].collides_with == "內文"
    assert findings[0].describe().startswith("第 3 頁「標題很長很長」文字超出框的下緣")
    assert "壓到「內文」" in findings[0].describe()


def test_text_reaching_the_page_edge_is_reported_as_cut_off():
    findings = lc._slide_findings(1, [], [_line("超出", 26, 5, 2.0)], 28, 15.75)
    assert [f.kind for f in findings] == ["page"]
    assert "被裁掉" in findings[0].describe()


def test_text_document_past_the_right_margin():
    lines = [_line("正常段落", 2, 3, 17), _line("太寬的表格內容", 2, 5, 18.5)]
    findings = lc._text_page_findings(1, lines, 21, 29.7, 2)
    assert [(f.kind, f.excerpt) for f in findings] == [("margin", "太寬的表格內容")]
    assert findings[0].overshoot_cm == pytest.approx(1.5)


def test_margins_come_from_the_master_page_in_use():
    style = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    fo = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
    styles = etree.fromstring(
        f'<r xmlns:style="{style}" xmlns:fo="{fo}">'
        '<style:page-layout style:name="pm1"><style:page-layout-properties '
        'fo:page-width="21cm" fo:margin-right="2cm"/></style:page-layout>'
        '<style:page-layout style:name="pm2"><style:page-layout-properties '
        'fo:page-width="21cm" fo:margin-right="1cm"/></style:page-layout>'
        '<style:master-page style:name="Standard" style:page-layout-name="pm1"/>'
        '<style:master-page style:name="HTML" style:page-layout-name="pm2"/></r>'
    )
    plain = etree.fromstring(f'<c xmlns:style="{style}"/>')
    uses_html = etree.fromstring(
        f'<c xmlns:style="{style}"><style:style style:master-page-name="HTML"/></c>'
    )
    assert lc._text_area_right_margins(plain, styles) == {21.0: 2.0}
    assert lc._text_area_right_margins(uses_html, styles) == {21.0: 1.0}


# -- reports that are not a verdict ---------------------------------------------


def test_spreadsheets_are_not_checked(tmp_path):
    report = check_layout(tmp_path / "x.ods", Path("soffice"))
    assert report.status == "unsupported"


def test_without_libreoffice_the_check_is_unavailable_not_ok(deck):
    report = check_layout(deck, None)
    assert report.status == "unavailable"
    assert not report.ok


def test_finding_wording():
    finding = LayoutFinding(2, "margin", "表格", "right", 1.25)
    assert finding.describe() == "第 2 頁「表格」超出右邊界 1.25 cm"


# -- end to end through LibreOffice ---------------------------------------------


def _stuff_first_text_frame(odp: Path, text: str) -> None:
    """Replace the text of slide 2's first text frame, leaving its box as is."""
    ns = {
        "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    }
    with zipfile.ZipFile(odp) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    content = etree.fromstring(parts["content.xml"])
    page = content.findall(".//draw:page", ns)[1]
    box = page.find(".//draw:frame/draw:text-box", ns)
    paragraph = box.find("text:p", ns)
    for child in list(box):
        if child is not paragraph:
            box.remove(child)
    for child in list(paragraph):
        paragraph.remove(child)
    paragraph.text = text
    parts["content.xml"] = etree.tostring(content, xml_declaration=True, encoding="UTF-8")
    tmp = odp.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w") as out:
        out.writestr(
            zipfile.ZipInfo("mimetype"), parts.pop("mimetype"), compress_type=zipfile.ZIP_STORED
        )
        for name, data in parts.items():
            out.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    shutil.move(tmp, odp)


@needs_soffice
def test_a_rendered_deck_passes(deck):
    report = check_layout(deck)
    assert report.status == "ok", [f.describe() for f in report.findings]


@needs_soffice
def test_overstuffed_frame_is_caught_on_its_page(deck):
    _stuff_first_text_frame(deck, "這一段文字會被塞到放不下為止。" * 40)
    report = check_layout(deck, find_soffice())
    assert report.status == "overflow"
    assert {f.page for f in report.findings} == {2}
    assert any(f.kind in ("frame", "page") for f in report.findings)


@needs_soffice
def test_a_too_wide_table_in_a_text_document(tmp_path, text_doc):
    html = tmp_path / "wide.html"
    html.write_text(
        '<html><body><table border="1" style="width:1400px"><tr>'
        f"<td>{'A' * 42}</td><td>{'B' * 42}</td><td>{'C' * 30}</td>"
        "</tr></table><p>正常段落。</p></body></html>",
        encoding="utf-8",
    )
    run_soffice_convert(find_soffice(), html, "odt:writer8", tmp_path, trusted=True)
    report = check_layout(tmp_path / "wide.odt", find_soffice())
    assert report.status == "overflow"
    assert "AAAA" in report.findings[0].excerpt

    clean = check_layout(text_doc, find_soffice())
    assert clean.status == "ok", [f.describe() for f in clean.findings]


# -- command line ---------------------------------------------------------------


def test_cli_reports_a_missing_file_as_no_verdict(tmp_path, capsys):
    assert main([str(tmp_path / "nope.odp")]) == 2
    assert "找不到檔案" in capsys.readouterr().out


@needs_soffice
def test_cli_exit_status_and_json(deck, tmp_path, capsys):
    import json

    assert main([str(deck), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"

    _stuff_first_text_frame(deck, "這一段文字會被塞到放不下為止。" * 40)
    assert main([str(deck), "--json", "--png", str(tmp_path / "png")]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "overflow"
    assert payload["findings"][0]["page"] == 2
    assert all(Path(p).exists() for p in payload["pages"])


# -- untrusted input ------------------------------------------------------------


def test_an_oversized_xml_part_is_refused_not_loaded(deck, monkeypatch):
    monkeypatch.setattr(lc, "_MAX_XML_BYTES", 1024)
    report = lc.check_layout_pdf(deck, deck)
    assert report.status == "unavailable" and "超過" in report.message


def test_a_file_named_like_an_option_is_passed_as_a_path(tmp_path):
    from layoutcheck.soffice import _build_soffice_cmd

    argv = _build_soffice_cmd(Path("soffice"), Path("-env:x.odp"), "pdf", tmp_path, tmp_path)
    assert Path(argv[-1]).is_absolute()


@needs_soffice
def test_a_picture_linked_from_outside_the_document_is_not_fetched(deck, tmp_path):
    """A deck that links to a local file must render without that file's pixels."""
    import pymupdf

    from layoutcheck import render_pages

    secret = tmp_path / "secret.png"
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 64))
    pix.set_rect(pix.irect, (255, 0, 255))
    pix.save(secret)

    ns = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
    with zipfile.ZipFile(deck) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    content = etree.fromstring(parts["content.xml"])
    page = content.find(f".//{{{ns}}}page")
    frame = etree.SubElement(page, f"{{{ns}}}frame")
    for key, value in (("x", "2cm"), ("y", "2cm"), ("width", "10cm"), ("height", "10cm")):
        frame.set(f"{{urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0}}{key}", value)
    image = etree.SubElement(frame, f"{{{ns}}}image")
    image.set("{http://www.w3.org/1999/xlink}href", secret.as_uri())
    image.set("{http://www.w3.org/1999/xlink}type", "simple")
    parts["content.xml"] = etree.tostring(content, xml_declaration=True, encoding="UTF-8")
    with zipfile.ZipFile(deck, "w") as out:
        out.writestr(
            zipfile.ZipInfo("mimetype"), parts.pop("mimetype"), compress_type=zipfile.ZIP_STORED
        )
        for name, data in parts.items():
            out.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)

    first = render_pages(deck, tmp_path / "png", dpi=40)[0]
    shot = pymupdf.Pixmap(str(first))
    magenta = sum(
        1
        for x in range(0, shot.width, 4)
        for y in range(0, shot.height, 4)
        if shot.pixel(x, y)[:3] == (255, 0, 255)
    )
    assert magenta == 0


def test_a_renamed_word_file_is_refused_whatever_it_is_called(tmp_path):
    fake = tmp_path / "looks-like.odp"
    with zipfile.ZipFile(fake, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/_rels/document.xml.rels", "<Relationships/>")
    report = check_layout(fake, Path("soffice"))
    assert report.status == "unavailable" and "不是可以處理的文件格式" in report.message


def test_only_targets_inside_the_package_survive_sealing(deck, tmp_path):
    from layoutcheck.untrusted import sealed_copy

    xl = "http://www.w3.org/1999/xlink"
    table = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    text = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    form = "urn:oasis:names:tc:opendocument:xmlns:form:1.0"
    with zipfile.ZipFile(deck, "a") as z:
        z.writestr(
            "Object 1/content.xml",
            f'<r xmlns:xlink="{xl}" xmlns:table="{table}" xmlns:text="{text}" xmlns:form="{form}">'
            '<a xlink:href="file:///etc/passwd"/>'
            '<a xlink:href="%2e%2e/%2e%2e/outside.png"/>'
            '<a xlink:href="..\\..\\outside2.png"/>'
            '<a xlink:href="Pictures/not-in-package.png"/>'
            '<keep xlink:href="../Pictures/deco.svg"/>'
            '<keep2 xlink:href="#anchor"/>'
            '<text:a xlink:href="https://example.com/clickable"/>'
            '<form:image form:image-data="http://example.com/beacon.png"/>'
            '<text:dde-connection-decl text:name="d"/>'
            "<table:table-cell table:formula=\"of:=WEBSERVICE(&quot;http://example.com/x&quot;)\"/>"
            '<table:table-cell table:formula="of:=SUM([.A1:.A3])"/>'
            "</r>",
        )
    out = tmp_path / "sealed"
    out.mkdir()
    with zipfile.ZipFile(sealed_copy(deck, out)) as z:
        nested = z.read("Object 1/content.xml").decode()
    for gone in ("passwd", "outside", "not-in-package", "beacon", "dde-connection", "WEBSERVICE"):
        assert gone not in nested, gone
    for kept in ("../Pictures/deco.svg", "#anchor", "example.com/clickable", "SUM("):
        assert kept in nested, kept


def _with_member(deck, name, data):
    with zipfile.ZipFile(deck, "a") as z:
        z.writestr(name, data)
    return deck


@pytest.fixture
def out(tmp_path):
    path = tmp_path / "sealed"
    path.mkdir()
    return path


def test_the_sealed_copy_never_overwrites_the_original(deck):
    from layoutcheck.untrusted import sealed_copy

    with pytest.raises(ValueError, match="不能寫回原檔"):
        sealed_copy(deck, deck.parent)


def test_a_part_that_does_not_parse_refuses_the_whole_document(deck, out):
    from layoutcheck.untrusted import sealed_copy

    _with_member(deck, "Object 1/content.xml", "<r><unclosed></r>")
    with pytest.raises(ValueError, match="讀不懂"):
        sealed_copy(deck, out)


def test_embedded_svg_is_sealed_too(deck, out):
    from layoutcheck.untrusted import sealed_copy

    _with_member(
        deck,
        "Pictures/x.svg",
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        "<style>@import url(http://example.com/a.css); .a{fill:url(#g)}</style>"
        '<image xlink:href="file:///etc/passwd"/><image href="http://example.com/b.png"/>'
        '<rect style="fill:url(http://example.com/c.svg#p)"/>'
        '<image href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABh6FO1AAAAABJRU5ErkJggg=="/><use href="#g"/>'
        '<image href="data:image/png;base64,PHN2Zy8+"/>'
        '<image href="data:image/svg+xml;base64,PHN2Zy8+"/></svg>',
    )
    with zipfile.ZipFile(sealed_copy(deck, out)) as z:
        svg = z.read("Pictures/x.svg").decode()
    assert "passwd" not in svg and "example.com" not in svg
    assert "svg+xml" not in svg and "PHN2Zy8+" not in svg  # markup, whatever it calls itself
    assert "data:image/png" in svg and "url(#g)" in svg and 'href="#g"' in svg


def test_a_package_that_is_two_formats_at_once_is_refused(deck, out):
    from layoutcheck.untrusted import sealed_copy

    _with_member(deck, "[Content_Types].xml", "<Types/>")
    with pytest.raises(ValueError, match="同時像"):
        sealed_copy(deck, out)


def test_name_and_content_must_agree(deck, out):
    from layoutcheck.untrusted import sealed_copy

    renamed = Path(shutil.copy(deck, deck.with_name("really-a-deck.odt")))
    with pytest.raises(ValueError, match="對不上"):
        sealed_copy(renamed, out)


def test_svg_tricks_do_not_get_past_sealing(deck, out):
    from layoutcheck.untrusted import sealed_copy as seal

    _with_member(
        deck,
        "Pictures/tricky.bin",  # no .svg name, no svg namespace, a comment first
        " " * 5000 + "<!-- hi --><svg><style>.a{fill:u\\72l(http://example.com/esc)}<!-- x -->"
        "@import 'http://example.com/late.css';</style>"
        '<rect fill="url(http://example.com/attr#p)" mask="url(#m)"/></svg>',
    )
    with zipfile.ZipFile(seal(deck, out)) as z:
        svg = z.read("Pictures/tricky.bin").decode()
    assert "example.com" not in svg and "url(#m)" in svg


def test_compressed_markup_is_refused(deck, out):
    import gzip

    from layoutcheck.untrusted import sealed_copy as seal

    _with_member(deck, "Pictures/x.svgz", gzip.compress(b"<svg/>"))
    with pytest.raises(ValueError, match="壓縮過"):
        seal(deck, out)


def test_a_photo_with_xml_metadata_is_still_just_a_photo(deck, out):
    from layoutcheck.untrusted import sealed_copy as seal

    photo = b"\xff\xd8\xff\xe1" + b"<?xml version='1.0'?><x:xmpmeta" + b"\x00" * 64
    _with_member(deck, "Pictures/photo.jpg", photo)
    with zipfile.ZipFile(seal(deck, out)) as z:
        assert z.read("Pictures/photo.jpg") == photo


def test_a_picture_signature_does_not_excuse_markup(deck, out):
    from layoutcheck.untrusted import sealed_copy as seal

    _with_member(deck, "Pictures/fake.png",
        b"\x89PNG\r\n\x1a\n<svg><image href='http://example.com/x'/></svg>",
    )
    with pytest.raises(ValueError, match="讀不懂"):
        seal(deck, out)


def test_doctype_base_inline_objects_and_indirect_formulas_do_not_travel(deck, out):
    from layoutcheck.untrusted import sealed_copy as seal

    office = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    table = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    _with_member(
        deck,
        "Object 2/content.xml",
        '<!DOCTYPE r [<!ENTITY leak SYSTEM "file:///etc/passwd">]>'
        f'<r xmlns:office="{office}" xmlns:table="{table}" xml:base="file:///etc/">'
        "<office:binary-data>PHN2Zy8+</office:binary-data>"
        "<office:binary-data>iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABh6FO1AAAAABJRU5ErkJggg==</office:binary-data>"
        '<table:c table:condition="of:INDIRECT(&quot;x&quot;)" table:formula="of:=1+1"/>'
        "</r>",
    )
    with zipfile.ZipFile(seal(deck, out)) as z:
        part = z.read("Object 2/content.xml").decode()
    for gone in ("DOCTYPE", "passwd", "xml:base", "PHN2Zy8+", "INDIRECT"):
        assert gone not in part, gone
    assert "iVBORw0KGgo" in part and "of:=1+1" in part


def test_references_into_other_files_are_dropped_wherever_they_sit(deck, out):
    from layoutcheck.untrusted import sealed_copy as seal

    table = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    _with_member(
        deck,
        "Object 3/content.xml",
        f'<r xmlns:table="{table}">'
        "<table:n table:cell-range-address=\"'file:///etc/passwd'#$Sheet1.A1\"/>"
        '<table:c table:formula="oooc:=[.A1]"/>'
        '<table:c table:formula="of:=SUM([.A1:.A3])" table:base-cell-address="$S.$A$1"/>'
        "</r>",
    )
    with zipfile.ZipFile(seal(deck, out)) as z:
        part = z.read("Object 3/content.xml").decode()
    assert "passwd" not in part and "oooc:" not in part
    assert "of:=SUM" in part and "base-cell-address" in part
