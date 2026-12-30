import io
import os
import re
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pymupdf as pdf
from PIL import Image

CSS = """body{margin:0 5%;line-height:1.75;overflow-wrap:anywhere}
h1,h2{line-height:1.45;page-break-after:avoid}h1{font-size:1.55em;margin:1.8em 0 1em}h2{font-size:1.2em;margin:1.5em 0 .8em}
p{margin:0 0 .75em;orphans:2;widows:2}.label{font-size:.85em;margin-top:1.4em}.item{margin-left:1em}
.quote{margin:1em .4em;border-left:.15em solid #998563;padding-left:.8em;font-size:.95em}
figure{text-align:center;margin:1em 0}img{max-width:100%;max-height:92vh;height:auto}
table{width:100%;border-collapse:collapse;font-size:.9em}td{border:1px solid #999;padding:.35em;vertical-align:top}
li{margin-bottom:.7em}a{color:inherit}"""
CONTAINER = '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'


def xhtml(title, body):
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">'
        f'<head><title>{escape(title)}</title><link rel="stylesheet" href="style.css" type="text/css"/></head><body>{body}</body></html>'
    )


def publish(source, target):
    for index in range(10000):
        dest = (
            target
            if not index
            else target.with_name(f"{target.stem} ({index}){target.suffix}")
        )
        try:
            os.link(source, dest)
            return dest
        except FileExistsError:
            continue
    raise ValueError("重名文件过多")


def picture(doc, rows):
    first = rows[0]
    box = first.box
    # Render visible pixels: preserves masks, embedded rotations and crop boundaries.
    scale = min(4, 4800 / max(box.width, box.height))
    parts = []
    for i, r in enumerate(rows):
        page = doc[r.page - 1]
        clip = pdf.Rect(r.box)
        if len(rows) == 2:
            # Mirrored page margins: the next page resumes exactly at the cut.
            if i == 0:
                clip.y1 = box.y0 + box.y0 - rows[1].box.y0
            else:
                clip.y0 = box.y0
        clip = (clip * page.rotation_matrix) & page.rect
        if clip.is_empty:
            raise ValueError(f"第 {r.page} 页插图边界异常")
        pix = page.get_pixmap(
            matrix=pdf.Matrix(scale, scale), clip=clip, alpha=False, annots=False
        )
        parts.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    image = Image.new(
        "RGB", (max(p.width for p in parts), sum(p.height for p in parts)), "white"
    )
    offset = 0
    for part in parts:
        image.paste(part, (0, offset))
        offset += part.height
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=91, subsampling=0)
    return buf.getvalue()


def sections(blocks, title):
    current = []
    heading = title
    for b in blocks:
        if b.kind == "h1":
            intro = []
            while (
                current
                and current[-1].kind == "label"
                and current[-1].rows[-1].page == b.rows[0].page
            ):
                intro.insert(0, current.pop())
            if current:
                yield heading, current
            heading = b.text
            current = intro
        current.append(b)
    if current:
        yield heading, current


def write_book(z, doc, blocks, title):
    z.writestr("mimetype", "application/epub+zip", ZIP_STORED)
    z.writestr("META-INF/container.xml", CONTAINER)
    z.writestr("style.css", CSS)
    manifest = [
        '<item id="style" href="style.css" media-type="text/css"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
    ]
    spine = []
    nav = []
    images = 0
    for idx, (heading, group) in enumerate(sections(blocks, title)):
        path = f"s{idx}.xhtml"
        manifest.append(
            f'<item id="s{idx}" href="{path}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="s{idx}"/>')
        nav.append(f'<li><a href="{path}">{escape(heading)}</a></li>')
        parts = []
        for i, b in enumerate(group):
            text = escape(b.text)
            if b.kind == "image":
                images += 1
                name = f"i{images}.jpg"
                z.writestr(name, picture(doc, b.rows), ZIP_STORED)
                manifest.append(
                    f'<item id="i{images}" href="{name}" media-type="image/jpeg"/>'
                )
                parts.append(
                    f'<figure><img src="{name}" alt="插图 {images}"/></figure>'
                )
            elif b.kind == "cell":
                _, col, count = b.rows[0].cell
                if i == 0 or group[i - 1].kind != "cell":
                    parts.append("<table>")
                if col == 0:
                    parts.append("<tr>")
                parts.append(f"<td>{text}</td>")
                if col == count - 1:
                    parts.append("</tr>")
                if i + 1 == len(group) or group[i + 1].kind != "cell":
                    parts.append("</table>")
            elif b.kind in ("h1", "h2"):
                parts.append(f"<{b.kind}>{text}</{b.kind}>")
            else:
                parts.append(f'<p class="{b.kind}">{text}</p>')
        z.writestr(path, xhtml(heading, "".join(parts)))
    z.writestr(
        "nav.xhtml",
        xhtml(
            title,
            '<nav epub:type="toc"><h1>目录</h1><ol>' + "".join(nav) + "</ol></nav>",
        ),
    )
    author = doc.metadata.get("author", "")
    creator = f"<dc:creator>{escape(author)}</dc:creator>" if author else ""
    date = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    z.writestr(
        "book.opf",
        f"""<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:uuid:{uuid4()}</dc:identifier>
    <dc:title>{escape(title)}</dc:title>{creator}<dc:language>zh-CN</dc:language><meta property="dcterms:modified">{date}</meta></metadata>
    <manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>""",
    )
    return len(nav)


def verify(path, blocks):
    with ZipFile(path) as z:
        if (
            z.testzip()
            or z.namelist()[0] != "mimetype"
            or z.getinfo("mimetype").compress_type != ZIP_STORED
        ):
            raise ValueError("EPUB 容器异常")
        root = ET.fromstring(z.read("META-INF/container.xml")).find(".//{*}rootfile")
        opf = ET.fromstring(z.read(root.attrib["full-path"]))
        files = {item.get("id"): item.get("href") for item in opf.find("{*}manifest")}
        paths = [files[item.get("idref")] for item in opf.find("{*}spine")]
        nav = ET.fromstring(z.read(files["nav"]))
        if paths != [a.get("href") for a in nav.iterfind(".//{*}a")] or not set(
            files.values()
        ) <= set(z.namelist()):
            raise ValueError("目录与资源不匹配")
        text = []
        images = []
        for name in paths:
            body = ET.fromstring(z.read(name)).find("{*}body")
            text.extend(body.itertext())
            for node in body.iterfind(".//{*}img"):
                image = node.attrib["src"]
                Image.open(io.BytesIO(z.read(image))).load()
                images.append(image)
        expected = "".join(b.text for b in blocks)
        raw = "".join(r.text for b in blocks for r in b.rows)
        if "".join(text) != expected or re.sub(r"\s", "", expected) != re.sub(
            r"\s", "", raw
        ):
            raise ValueError("正文回读不一致")
        if len(set(images)) != len(images) or len(images) != sum(
            b.kind == "image" for b in blocks
        ):
            raise ValueError("图片回读不一致")


def convert(doc, blocks, out):
    title = Path(doc.name).stem
    if (
        blocks[0].kind == "h1"
        and len(blocks[0].text) <= 50
        and (
            blocks[0].rows[0].size == max(b.rows[0].size for b in blocks)
            and sum(b.rows[0].size == blocks[0].rows[0].size for b in blocks) == 1
        )
    ):
        title = blocks[0].text
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as folder:
        tmp = Path(folder) / "book.epub"
        with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as z:
            nodes = write_book(z, doc, blocks, title)
        verify(tmp, blocks)
        return publish(tmp, out / (Path(doc.name).stem + ".epub")), nodes
