"""澄光附件解析。工程只保存可预览的文字与图片，不持有客户端路径。"""

import base64
import csv
from io import BytesIO, StringIO
from pathlib import Path
from threading import Lock
from zipfile import ZipFile

from pydantic import Field

from .model import Model


class Picture(Model):
    label: str
    url: str = Field(pattern=r"^data:image/(png|jpeg);base64,[A-Za-z0-9+/]+=*$")


class Attachment(Model):
    name: str = Field(min_length=1)
    text: str = ""
    images: list[Picture] = Field(default_factory=list)

    def describe(self, *, include_text=True):
        lines = [f"附件《{self.name}》"]
        if include_text and self.text:
            lines.append(self.text)
        if self.images:
            lines.append("图像列表：" + "、".join(pic.label for pic in self.images))
        return "\n".join(lines)


def user_message(text, attachments=()):
    if not attachments:
        return {"role": "user", "content": text}
    parts = [{"type": "text", "text": text}]
    for i, file in enumerate(attachments, 1):
        parts.append({"type": "text", "text": f"\n资料 {i} · " + file.describe()})
        for pic in file.images:
            parts.append({"type": "text", "text": pic.label})
            parts.append({"type": "image_url", "image_url": {"url": pic.url}})
    if all(part["type"] == "text" for part in parts):
        return {"role": "user", "content": "\n".join(part["text"] for part in parts)}
    return {"role": "user", "content": parts}


def _picture(image, label, *, photo=False):
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(image)
    image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    mime = "jpeg" if photo else "png"
    out = BytesIO()
    image.convert("RGB" if photo else "RGBA").save(out, format=mime, quality=92)
    encoded = base64.b64encode(out.getvalue()).decode("ascii")
    return Picture(label=f"{label} · {image.width}×{image.height}", url=f"data:image/{mime};base64,{encoded}")


# PDFium 不允许在多个工作线程同时调用。
_pdf_lock = Lock()


def _pdf(file, data, visual):
    import pypdfium2 as pdfium

    text = []
    with _pdf_lock:
        document = pdfium.PdfDocument(data)
        try:
            for n in range(len(document)):
                page = document[n]
                label = f"第 {n+1} 页"
                body = page.get_textpage().get_text_bounded().strip()
                if body:
                    text.append(f"{label}\n{body}")
                if visual or not body:
                    scale = min(2.5, 2048/max(page.get_size()))
                    bitmap = page.render(scale=scale)
                    file.images.append(_picture(bitmap.to_pil(), label, photo=True))
                    bitmap.close()
                    if sum(len(pic.url) for pic in file.images) > 40*1024*1024:
                        raise ValueError("PDF 图像过大，请分段上传或关闭逐页附图。")
                page.close()
        finally:
            document.close()
    file.text = "\n\n".join(text)


def _table(rows):
    out = StringIO()
    csv.writer(out, delimiter="\t", lineterminator="\n").writerows(rows)
    return out.getvalue().rstrip("\n")


def _office(file, data, ext):
    stream = BytesIO(data)
    if ext == "docx":
        from docx import Document
        from docx.table import Table

        document = Document(stream)
        items = []
        for block in document.iter_inner_content():
            if isinstance(block, Table):
                items.append(_table([cell.text for cell in row.cells] for row in block.rows))
            else:
                items.append(block.text)
        file.text = "\n".join(items).strip()
        for i, part in enumerate(document.part.package.image_parts, 1):
            _embedded(file, part.blob, f"文档插图 {i}")
    elif ext == "pptx":
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        items = []
        for i, slide in enumerate(Presentation(stream).slides, 1):
            items.append(f"第 {i} 张幻灯片")
            for shape in slide.shapes:
                if shape.has_text_frame:
                    items.append(shape.text)
                elif shape.has_table:
                    items.append(_table([cell.text for cell in row.cells] for row in shape.table.rows))
                elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    _embedded(file, shape.image.blob, f"幻灯片 {i} · {shape.name}")
        file.text = "\n".join(items) + file.text
    else:
        from python_calamine import CalamineError, CalamineWorkbook

        sheets = []
        try:
            with CalamineWorkbook.from_filelike(stream) as book:
                for index, name in enumerate(book.sheet_names):
                    sheet = book.get_sheet_by_index(index)
                    if sheet.start is not None:
                        row, column = sheet.start
                        sheets.append(f"工作表《{name}》 · 起始行 {row+1} 列 {column+1}\n"
                                      + _table(sheet.to_python(skip_empty_area=True)))
        except CalamineError as exc:
            raise ValueError(f"工作簿无法读取。{exc}") from exc
        file.text = "\n\n".join(sheets)


def _embedded(file, data, label):
    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as image:
            file.images.append(_picture(image, label, photo=image.format == "JPEG"))
    except OSError:
        file.text += f"\n[{label} 无法解码，请另附截图]"


def _text(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise ValueError("无法识别二进制格式，请另存为常用文档或文本。")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def parse_attachment(filename, data, visual=False):
    from PIL import Image

    if not data or len(data) > 32*1024*1024:
        raise ValueError("请上传非空文件，单个文件不超过 32 MiB。")
    file = Attachment(name=Path(filename).name)
    ext = Path(file.name).suffix.lower().lstrip(".")
    if ext in ("png", "jpg", "jpeg", "gif", "bmp", "webp", "tif", "tiff"):
        with Image.open(BytesIO(data)) as image:
            label = "首帧" if getattr(image, "n_frames", 1) > 1 else "原图"
            file.images.append(_picture(image, label, photo=image.format == "JPEG"))
    elif ext == "pdf":
        _pdf(file, data, visual)
    elif ext in ("docx", "pptx", "xlsx", "xls", "xlsm", "xlsb", "ods"):
        if data.startswith(b"PK"):
            with ZipFile(BytesIO(data)) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 128*1024*1024:
                    raise ValueError("文档解包后超过 128 MiB，请拆分后上传。")
        _office(file, data, ext)
    elif ext in ("doc", "ppt", "docm", "pptm", "ppsx", "rtf", "odt", "odp"):
        raise ValueError("请另存为 DOCX、PPTX 或 PDF 再上传。")
    else:
        file.text = _text(data)
    if not file.text.strip() and not file.images:
        raise ValueError("未找到可读取的文字或图片。")
    return file
