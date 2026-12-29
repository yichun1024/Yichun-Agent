"""Knowledge corpus loaders for xlsx and docx datasets."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def load_xlsx_documents(path: str | Path, *, sheet: str | None = None) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb[wb.sheetnames[0]]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        return []
    headers = [str(h).strip() if h is not None else f"col_{i}" for i, h in enumerate(rows[0])]
    docs: list[dict[str, Any]] = []
    for row in rows[1:]:
        if row is None or all(cell is None for cell in row):
            continue
        data = {
            headers[i]: ("" if cell is None else str(cell).strip()) for i, cell in enumerate(row) if i < len(headers)
        }
        content = "；".join(f"{k}: {v}" for k, v in data.items() if v)
        if content:
            docs.append({"content": content, "meta": data})
    return docs


def load_docx_documents(path: str | Path) -> list[dict[str, Any]]:
    from docx import Document

    doc = Document(str(path))
    docs: list[dict[str, Any]] = []
    heading = ""
    buffer: list[str] = []

    def _flush() -> None:
        if buffer:
            docs.append({"content": "\n".join(buffer).strip(), "meta": {"heading": heading}})
            buffer.clear()

    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading") or style.startswith("标题"):
            _flush()
            heading = text
            buffer.append(text)
        else:
            buffer.append(text)
    _flush()
    return docs
