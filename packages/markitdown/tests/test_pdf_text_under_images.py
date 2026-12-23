"""PD-1054: text that lies on an image must reach the output.

Synthetic PDFs built with PyMuPDF. A fake OpenAI-style client stands in for
the model, so nothing leaves the machine. Options as the CIOS upload passes them.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pymupdf
import pytest

from markitdown import MarkItDown

RULE = "Rule {p}.{i}: give customers at least 30 days notice of any fee increase."
CIOS_OPTIONS = dict(page_chunks=True, margins=0, header=False, footer=False)
W, H = 595, 842


def _client() -> MagicMock:
    client = MagicMock()
    client.chat.completions.create.return_value.choices[0].message.content = "A figure."
    return client


def _picture(width: int, height: int, gray: int = 120) -> pymupdf.Pixmap:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(gray)
    return pix


def _scanned_pdf(path: Path, share_of_page: float, pages: int = 3) -> Path:
    """Each page: one picture of the page with the recognised text on top, invisible.

    pymupdf4llm 0.3.4 keeps the text only when the picture covers more than
    90% of the page, so 0.85 is the case that lost all text.
    """
    doc = pymupdf.open()
    s = share_of_page**0.5
    for p in range(1, pages + 1):
        page = doc.new_page(width=W, height=H)
        rect = pymupdf.Rect((W - W * s) / 2, (H - H * s) / 2, (W + W * s) / 2, (H + H * s) / 2)
        page.insert_image(rect, pixmap=_picture(400, 560, 235), keep_proportion=False)
        for i in range(30):
            page.insert_text(
                (rect.x0 + 40 * s, rect.y0 + (60 + i * 20) * s),
                RULE.format(p=p, i=i),
                fontsize=9 * s,
                render_mode=3,
            )
    doc.save(path)
    return path


def _text_and_figure_pdf(path: Path, figure_text_lines: int = 0) -> Path:
    """Visible text with a figure in the top half.

    figure_text_lines puts that many lines of text on the figure.
    """
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    figure = pymupdf.Rect(60, 40, 535, 400)
    page.insert_image(figure, pixmap=_picture(300, 220))
    for i in range(figure_text_lines):
        page.insert_text((80, 70 + i * 20), f"Figure label {i}: fee schedule {i}", fontsize=9)
    for i in range(20):
        page.insert_text((60, 430 + i * 18), RULE.format(p=1, i=i), fontsize=9)
    doc.save(path)
    return path


def _convert(path: Path, client=None) -> str:
    kwargs = {"llm_client": client, "llm_model": "test-model"} if client else {}
    return MarkItDown(**kwargs).convert(str(path), **CIOS_OPTIONS).markdown


@pytest.mark.parametrize("share", [0.85, 0.95])
def test_scanned_page_text_reaches_the_output(tmp_path: Path, share: float) -> None:
    pdf = _scanned_pdf(tmp_path / "scan.pdf", share)
    out = _convert(pdf)
    for p in (1, 2, 3):
        for i in (0, 15, 29):
            assert RULE.format(p=p, i=i) in out


def test_scanned_page_images_are_not_described(tmp_path: Path) -> None:
    """The picture of a scanned page shows the text the output already has."""
    pdf = _scanned_pdf(tmp_path / "scan.pdf", 0.85)
    client = _client()
    out = _convert(pdf, client)
    assert client.chat.completions.create.call_count == 0
    assert "AI-Generated Image Description" not in out
    assert RULE.format(p=2, i=7) in out


def test_two_conversions_give_the_same_text(tmp_path: Path) -> None:
    """The model answers differently each time, as in production; the text must not."""
    pdf = _scanned_pdf(tmp_path / "scan.pdf", 0.85)
    answers = iter(f"Page picture, reading {n}." for n in range(100))
    client = MagicMock()
    client.chat.completions.create.side_effect = lambda *a, **k: MagicMock(
        choices=[MagicMock(message=MagicMock(content=next(answers)))]
    )
    assert _convert(pdf, client) == _convert(pdf, client)


def test_figure_on_a_text_page_is_still_described(tmp_path: Path) -> None:
    pdf = _text_and_figure_pdf(tmp_path / "figure.pdf")
    client = _client()
    out = _convert(pdf, client)
    assert client.chat.completions.create.call_count == 1
    assert "A figure." in out
    assert RULE.format(p=1, i=19) in out


def test_text_on_a_figure_is_kept_and_the_figure_described(tmp_path: Path) -> None:
    """Some text lies on the figure, most of the page does not: both kept."""
    pdf = _text_and_figure_pdf(tmp_path / "labels.pdf", figure_text_lines=12)
    client = _client()
    out = _convert(pdf, client)
    assert "Figure label 11: fee schedule 11" in out
    assert RULE.format(p=1, i=0) in out
    assert client.chat.completions.create.call_count == 1
    assert "A figure." in out




def test_tight_scan_pictures_are_not_described(tmp_path: Path) -> None:
    """Over 90% coverage the library keeps the text itself; the page pictures
    must still not be sent to the model, and two runs must give the same text."""
    pdf = _scanned_pdf(tmp_path / "tight.pdf", 0.95)
    client = _client()
    out = _convert(pdf, client)
    assert client.chat.completions.create.call_count == 0
    assert RULE.format(p=3, i=29) in out
    answers = iter(f"Reading {n}." for n in range(100))
    varying = MagicMock()
    varying.chat.completions.create.side_effect = lambda *a, **k: MagicMock(
        choices=[MagicMock(message=MagicMock(content=next(answers)))]
    )
    assert _convert(pdf, varying) == _convert(pdf, varying)


def test_scan_page_with_one_short_line_keeps_it(tmp_path: Path) -> None:
    """A scanned page with very little text, inside an otherwise text PDF."""
    doc = pymupdf.open()
    for p in range(2):
        page = doc.new_page(width=W, height=H)
        for i in range(30):
            page.insert_text((60, 60 + i * 20), RULE.format(p=p, i=i), fontsize=9)
    page = doc.new_page(width=W, height=H)
    s = 0.85**0.5
    rect = pymupdf.Rect((W - W * s) / 2, (H - H * s) / 2, (W + W * s) / 2, (H + H * s) / 2)
    page.insert_image(rect, pixmap=_picture(200, 280, 235), keep_proportion=False)
    page.insert_text((rect.x0 + 30, rect.y0 + 60), "Short OCR line 12ab", fontsize=9, render_mode=3)
    path = tmp_path / "sparse.pdf"
    doc.save(path)
    assert "Short OCR line 12ab" in _convert(path)


def test_big_labelled_chart_next_to_text_is_described(tmp_path: Path) -> None:
    """A large chart with labels on it, plus body text off it, is not a scan."""
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    chart = pymupdf.Rect(40, 40, W - 40, H * 0.8)
    page.insert_image(chart, pixmap=_picture(300, 300))
    # About 83% of the page's letters sit on the chart: well above a loose
    # "mostly on pictures" rule, still clearly not a scan.
    for i in range(12):
        page.insert_text((chart.x0 + 20, chart.y0 + 30 + i * 40), f"Chart label {i}: fee revenue {i}", fontsize=9)
    page.insert_text((40, H * 0.8 + 20), RULE.format(p=1, i=0), fontsize=9)
    path = tmp_path / "chart.pdf"
    doc.save(path)
    client = _client()
    out = _convert(path, client)
    assert client.chat.completions.create.call_count == 1
    assert "A figure." in out
    assert "Chart label 11: fee revenue 11" in out
    assert RULE.format(p=1, i=0) in out


def test_page_with_only_a_picture_is_logged(tmp_path: Path, caplog) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    for i in range(20):
        page.insert_text((60, 60 + i * 20), RULE.format(p=1, i=i), fontsize=9)
    page = doc.new_page(width=W, height=H)
    page.insert_image(pymupdf.Rect(60, 60, W - 60, H - 60), pixmap=_picture(200, 280))
    path = tmp_path / "picture_only.pdf"
    doc.save(path)
    with caplog.at_level("WARNING"):
        _convert(path)
    assert "pages with no text taken: [2]" in caplog.text


def test_photo_with_short_caption_is_described(tmp_path: Path) -> None:
    """A full-page photo whose only text is a caption on it is a photo, not a scan."""
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    s = 0.85**0.5
    rect = pymupdf.Rect((W - W * s) / 2, (H - H * s) / 2, (W + W * s) / 2, (H + H * s) / 2)
    page.insert_image(rect, pixmap=_picture(200, 280), keep_proportion=False)
    page.insert_text((rect.x0 + 20, rect.y1 - 20), "Branch opening, Port of Spain, 2018", fontsize=9)
    path = tmp_path / "photo.pdf"
    doc.save(path)
    client = _client()
    out = _convert(path, client)
    assert client.chat.completions.create.call_count == 1
    assert "A figure." in out
    assert "Branch opening, Port of Spain, 2018" in out


def test_few_labels_on_a_small_chart_are_kept(tmp_path: Path) -> None:
    """Most of the page is intact; only a few labels on a chart were dropped."""
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    chart = pymupdf.Rect(60, 40, 300, 200)
    page.insert_image(chart, pixmap=_picture(120, 80))
    for i in range(4):
        page.insert_text((chart.x0 + 10, chart.y0 + 30 + i * 30), f"Label {i} fee", fontsize=9)
    for i in range(14):
        page.insert_text((60, 240 + i * 16), RULE.format(p=1, i=i), fontsize=9)
    path = tmp_path / "labels.pdf"
    doc.save(path)
    client = _client()
    out = _convert(path, client)
    for i in range(4):
        assert f"Label {i} fee" in out
    assert RULE.format(p=1, i=13) in out
    assert client.chat.completions.create.call_count == 1
