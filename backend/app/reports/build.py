"""Report rendering. All formats receive the same rows and figures as the user interface."""

import csv
import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.clock import BERLIN

COLUMNS = (
    "Störung", "Status", "Priorität", "Kategorie", "Titel", "Vorgang", "Prozess", "Schnittstelle",
    "Team", "Fehlversuche", "Eröffnet", "Gelöst", "Wiederherstellung belegt",
)  # fmt: skip


@dataclass(frozen=True)
class ReportData:
    key: str
    workspace: str
    simulation: bool
    scope: str
    as_of: datetime
    filters: list[tuple[str, str]]
    figures: list[tuple[str, str]]
    sources: list[tuple[str, str]]
    rule_version: str
    rows: list[tuple[Any, ...]]

    def meta(self) -> list[tuple[str, str]]:
        kind = "Simulation mit fiktiven Daten" if self.simulation else "Betriebsdaten"
        return [
            ("Bericht", self.key),
            ("Datenart", kind),
            ("Arbeitsbereich", self.workspace),
            ("Sichtbereich", self.scope),
            ("Datenstand", stamp(self.as_of)),
            ("Regelkatalog", self.rule_version),
        ]


def stamp(value: datetime | None) -> str:
    return value.astimezone(BERLIN).strftime("%d.%m.%Y %H:%M:%S %z") if value else ""


def cell(value: Any) -> Any:
    """Text that a spreadsheet would run as a formula is stored as plain text."""
    if isinstance(value, datetime):
        return stamp(value)
    if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return "" if value is None else value


def _sections(data: ReportData) -> list[tuple[str, list[tuple[str, str]]]]:
    return [
        ("Angaben zum Bericht", data.meta()),
        ("Angewendete Filter", data.filters or [("Filter", "Keine")]),
        ("Kennzahlen", data.figures),
        ("Status der Quellen", data.sources or [("Quellen", "Keine Daten")]),
    ]


def to_csv(data: ReportData) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    for title, pairs in _sections(data):
        writer.writerow([title])
        writer.writerows([[cell(k), cell(v)] for k, v in pairs])
        writer.writerow([])
    writer.writerow(COLUMNS)
    writer.writerows([[cell(value) for value in row] for row in data.rows])
    return out.getvalue().encode("utf-8-sig")


def to_xlsx(data: ReportData) -> bytes:
    book = Workbook()
    overview = book.active
    assert overview is not None
    overview.title = "Übersicht"
    for title, pairs in _sections(data):
        overview.append([title])
        overview.cell(overview.max_row, 1).font = Font(bold=True)
        for key, value in pairs:
            overview.append([cell(key), cell(value)])
        overview.append([])
    overview.column_dimensions["A"].width = 38
    overview.column_dimensions["B"].width = 60
    sheet = book.create_sheet("Störungen")
    sheet.append(COLUMNS)
    for header in sheet[1]:
        header.font = Font(bold=True)
    for row in data.rows:
        sheet.append([cell(value) for value in row])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, name in enumerate(COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = max(14, len(name) + 4)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _fonts() -> tuple[str, str]:
    """DejaVu covers every character a user may type; Vera from reportlab is the local fallback."""
    if "Report" not in pdfmetrics.getRegisteredFontNames():
        folder = Path("/usr/share/fonts/truetype/dejavu")
        found = (folder / "DejaVuSans.ttf").exists()
        regular = str(folder / "DejaVuSans.ttf") if found else "Vera.ttf"
        bold = str(folder / "DejaVuSans-Bold.ttf") if found else "VeraBd.ttf"
        pdfmetrics.registerFont(TTFont("Report", regular))
        pdfmetrics.registerFont(TTFont("Report-Bold", bold))
    return "Report", "Report-Bold"


def to_pdf(data: ReportData) -> bytes:
    regular, bold = _fonts()
    body = ParagraphStyle("body", fontName=regular, fontSize=7.5, leading=10)
    strong = ParagraphStyle("strong", parent=body, fontName=bold)
    heading = ParagraphStyle("heading", fontName=bold, fontSize=11, leading=15, spaceBefore=8, spaceAfter=3)
    heading.keepWithNext = 1
    title = ParagraphStyle("title", fontName=bold, fontSize=17, leading=22, spaceAfter=4)

    def text(value: Any, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(str("" if value is None else value)), style)

    story: list[Any] = [text("Störungsbericht Marktprozesse", title)]
    if data.simulation:
        story.append(text("Simulation. Alle Unternehmen, Vorgänge und Kennungen sind fiktiv.", strong))
    for name, pairs in _sections(data):
        story.append(text(name, heading))
        table = Table([[text(k, strong), text(v)] for k, v in pairs], colWidths=[70 * mm, 190 * mm])
        table.setStyle(
            TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])
        )
        story.append(table)
    story.append(text(f"Störungen ({len(data.rows)})", heading))
    if data.rows:
        picked = (0, 1, 2, 3, 4, 5, 8, 10, 12)
        widths = [w * mm for w in (19, 23, 17, 35, 52, 32, 35, 27, 27)]
        # The full column name does not fit without breaking inside a word.
        header = [*(COLUMNS[i] for i in picked[:-1]), "Erholt am"]
        rows = [[text(name, strong) for name in header]]
        for row in data.rows:
            rows.append(
                [text(stamp(row[i])[:16] if isinstance(row[i], datetime) else row[i]) for i in picked]
            )
        table = Table(rows, colWidths=widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#c9d1d6")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef0")),
                ]
            )
        )
        story.append(table)
    else:
        story.append(Spacer(1, 2 * mm))
        story.append(text("Keine Daten für die gewählten Filter."))

    def footer(canvas: Any, document: Any) -> None:
        canvas.setFont(regular, 7)
        label = f"{data.key} · {'Simulation · ' if data.simulation else ''}Seite {document.page}"
        canvas.drawRightString(landscape(A4)[0] - 15 * mm, 8 * mm, label)

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=15 * mm,
        title=f"Störungsbericht {data.key}",
        author="SAP Utilities Integration Monitor",
        lang="de-DE",
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


RENDERERS = {
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "pdf": (to_pdf, "application/pdf"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}
