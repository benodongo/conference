import io
import textwrap
import zipfile
from xml.sax.saxutils import escape

from django.core.exceptions import ValidationError

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
{overrides}</Types>"""


def _archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content.encode("utf-8"))
    return buffer.getvalue()


def _text(value):
    value = str(value if value is not None else "")
    return escape("".join(char for char in value if char in "\t\n\r" or ord(char) >= 32))


def xlsx(header, rows):
    def column(number):
        result = ""
        while number:
            number, rest = divmod(number - 1, 26)
            result = chr(65 + rest) + result
        return result
    xml_rows = []
    for index, row in enumerate([header, *rows], 1):
        cells = "".join(
            f'<c r="{column(col)}{index}" t="inlineStr"><is><t xml:space="preserve">{_text(value)}</t></is></c>'
            for col, value in enumerate(row, 1)
        )
        xml_rows.append(f'<row r="{index}">{cells}</row>')
    return _archive({
        "[Content_Types].xml": CONTENT_TYPES.format(overrides='<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'),
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(xml_rows) + "</sheetData></worksheet>",
    })


def docx(title, paragraphs):
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{_text(value)}</w:t></w:r></w:p>' for value in [title, *paragraphs])
    return _archive({
        "[Content_Types].xml": CONTENT_TYPES.format(overrides='<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'),
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + body + "<w:sectPr/></w:body></w:document>",
    })


def pdf(title, paragraphs):
    lines = []
    for paragraph in [title, "", *paragraphs]:
        for line in str(paragraph).splitlines() or [""]:
            lines.extend(textwrap.wrap(line, width=95) or [""])
    try:
        encoded = [line.encode("cp1252") for line in lines]
    except UnicodeEncodeError as exc:
        raise ValidationError("This simple PDF renderer supports Western European text. Use Word/Excel or browser Print to PDF for other scripts.") from exc
    pages = [encoded[index:index + 48] for index in range(0, len(encoded), 48)]
    objects = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    page_ids = []
    for page in pages:
        page_id = len(objects) + 1
        stream_id = page_id + 1
        page_ids.append(page_id)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>".encode())
        stream = b"BT /F1 10 Tf 45 795 Td 15 TL\n"
        for line in page:
            escaped = line.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            stream += b"(" + escaped + b") Tj T*\n"
        stream += b"ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{' '.join(f'{item} 0 R' for item in page_ids)}] >>".encode()
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, content in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode() + content + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def calendar(conference, sessions):
    def text(value):
        return str(value).replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")
    def fold(line):
        chunks, current = [], ""
        for char in line:
            if len((current + char).encode("utf-8")) > 73:
                chunks.append(current)
                current = " "
            current += char
        return "\r\n".join([*chunks, current])
    from datetime import UTC
    from django.utils import timezone
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//DSA//Conference Cloud//EN"]
    for session in sessions:
        lines += [
            "BEGIN:VEVENT", f"UID:session-{conference.pk}-{session.pk}@dsa.invalid",
            f"DTSTAMP:{timezone.now().astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"DTSTART:{session.starts_at.astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"DTEND:{session.ends_at.astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"SUMMARY:{text(session.title)}", f"LOCATION:{text(session.room)}", "END:VEVENT",
        ]
    return "\r\n".join(fold(line) for line in [*lines, "END:VCALENDAR"]) + "\r\n"
