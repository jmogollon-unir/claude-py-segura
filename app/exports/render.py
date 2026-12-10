"""Turns headers and rows into CSV, PDF and ZIP bytes. No data access, no commands."""

import csv
import io
import re
import zipfile
from collections.abc import Sequence

from fpdf import FPDF

from app.services.errors import ExportTooLarge

Row = Sequence[object]

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")
# A spreadsheet that splits on ";" (usual in Spanish locales) would start a new cell
# after each one, even inside a quoted value.
_FORMULA_AFTER_SEMICOLON = re.compile(r"(;\s*)(?=[=+\-@＝＋－＠])")
_LINE_BREAKS = re.compile(r"[\r\n\t]+")


def neutralize(value: str) -> str:
    """Makes a cell inert in spreadsheets by prefixing it with an apostrophe."""
    dangerous = value.startswith(_FORMULA_PREFIXES) or value.lstrip().startswith(
        _FORMULA_PREFIXES
    )
    # Line breaks are flattened so no line of a value can begin a row of its own.
    value = _LINE_BREAKS.sub(" ", value)
    value = _FORMULA_AFTER_SEMICOLON.sub(r"\1'", value)
    return f"'{value}" if dangerous else value


def _check_size(size: int, max_bytes: int) -> None:
    if size > max_bytes:
        raise ExportTooLarge(
            "La exportación supera el tamaño máximo. Acota los filtros."
        )


def render_csv(headers: Row, rows: Sequence[Row], max_bytes: int) -> bytes:
    output = io.BytesIO()
    output.write("\ufeff".encode())  # lets Excel recognise UTF-8
    line = io.StringIO()
    writer = csv.writer(line, quoting=csv.QUOTE_ALL)
    for row in (headers, *rows):
        writer.writerow(
            [neutralize(cell) if isinstance(cell, str) else cell for cell in row]
        )
        output.write(line.getvalue().encode())
        line.seek(0)
        line.truncate()
        _check_size(output.tell(), max_bytes)
    return output.getvalue()


def _printable(value: object) -> str:
    """The built-in PDF fonts cover Windows-1252; anything else is shown as "?"."""
    return str(value).encode("cp1252", errors="replace").decode("cp1252")


def render_pdf(
    title: str,
    subtitle: str,
    headers: Row,
    rows: Sequence[Row],
    column_widths: Sequence[int],
    max_bytes: int,
) -> bytes:
    pdf = FPDF(orientation="landscape", format="A4")
    pdf.core_fonts_encoding = "cp1252"
    pdf.set_title(title)
    pdf.add_page()
    pdf.set_font("Helvetica", style="B", size=14)
    pdf.cell(0, 9, _printable(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    pdf.cell(0, 6, _printable(subtitle), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    with pdf.table(col_widths=tuple(column_widths), text_align="LEFT") as table:
        for values in (headers, *rows):
            row = table.row()
            for value in values:
                row.cell(_printable(value))
    content = bytes(pdf.output())
    _check_size(len(content), max_bytes)
    return content


def render_zip(files: dict[str, bytes], max_bytes: int) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    _check_size(output.tell(), max_bytes)
    return output.getvalue()
