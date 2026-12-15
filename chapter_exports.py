"""Deliver only authorized, filtered data as an Excel-friendly CSV file."""

import csv
from io import StringIO

from flask import Response


def spreadsheet_cell(value):
    if not isinstance(value, str):
        return value
    # Keep user-entered names and titles as text even when a spreadsheet
    # program would otherwise interpret them as formulas.
    stripped = value.lstrip("\ufeff \t\r\n\v\f")
    if stripped.startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def csv_download(name, columns, rows):
    stream = StringIO(newline="")
    stream.write("\ufeff")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([spreadsheet_cell(cell) for cell in row])
    return Response(
        stream.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.csv"',
            "Cache-Control": "private, no-store",
        },
    )
