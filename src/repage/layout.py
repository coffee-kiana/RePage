"""Extract single-column PDFs into ordered, traceable text and image blocks."""

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import median

import pymupdf as pdf


@dataclass
class Row:
    page: int
    box: pdf.Rect
    size: float
    text: str = ""
    ref: int = 0
    bold: bool = False
    edge: tuple = ()
    cell: tuple = ()


@dataclass
class Block:
    kind: str
    rows: list[Row]

    @property
    def text(self):
        result = ""
        for row in self.rows:
            if re.search("[a-zA-Z]$", result) and re.match("[a-zA-Z]", row.text):
                result += " "
            result += row.text
        return result


def grid(page, lines):
    # Adjacent horizontal rules repeated at identical column boundaries.
    rules = defaultdict(list)
    for path in page.get_drawings():
        box = path["rect"]
        if box.height < 2 and box.width > 20:
            rules[round(box.y0)].append((round(box.x0), round(box.x1)))
    groups = defaultdict(list)
    for y, spans in rules.items():
        spans.sort()
        if len(spans) >= 2 and all(a[1] == b[0] for a, b in itertools.pairwise(spans)):
            groups[tuple(spans)].append(y)
    for spans, ys in groups.items():
        if len(ys) < 3:
            continue
        ys.sort()
        height = median(b - a for a, b in itertools.pairwise(ys))
        for n, (top, bottom) in enumerate(
            zip([ys[0] - height * 0.7] + ys, ys + [ys[-1] + height])
        ):
            cells = [
                [
                    r
                    for r in lines
                    if top <= r.box.y0 < bottom
                    and x <= r.box.x0
                    and r.box.x1 <= end + 1
                ]
                for x, end in spans
            ]
            if all(cells):
                for col, cell in enumerate(cells):
                    for r in cell:
                        r.cell = (top, col, len(cells))


def extract(doc):
    rows, warnings = [], defaultdict(list)
    for page in doc:
        num = page.number + 1
        width, height = page.cropbox.width, page.cropbox.height
        if page.rotation:
            warnings["rotation"].append(num)
        lines = []
        for block in page.get_text(
            "dict", flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
        )["blocks"]:
            for line in block.get("lines", []):
                spans = line["spans"]
                text = "".join(s["text"] for s in spans).strip().replace("\xa0", " ")
                if not text:
                    continue
                if "\ufffd" in text or line["dir"][0] < 0.95:
                    warnings["encoding_or_direction"].append(num)
                span = max(spans, key=lambda s: len(s["text"]))
                box = pdf.Rect(line["bbox"])
                row = Row(
                    num,
                    box,
                    round(span["size"], 1),
                    text,
                    bold=bool(span["flags"] & 16),
                )
                pos = (box.y0 + box.y1) / (2 * height)
                if pos < 0.09 or pos > 0.91:
                    key = re.sub(r"\d+", "#", re.sub(r"\s+", "", text))
                    row.edge = (
                        round(pos * 40),
                        round((box.x0 + box.x1) / width * 5),
                        key,
                    )
                lines.append(row)
        images = []
        for im in page.get_image_info(xrefs=True):
            rect = pdf.Rect(im["bbox"])
            if rect.height < width * 0.008 or rect.width < width * 0.008:
                continue  # hairline decoration
            images.append(Row(num, rect, 0, ref=im["xref"]))
        if not lines and not images:
            warnings["empty_page"].append(num)
        ordered = sorted(lines, key=lambda r: r.box.y0)
        aligned = sum(
            abs(a.box.y0 - b.box.y0) < a.size * 0.4
            and a.box.width > width * 0.24
            and b.box.width > width * 0.24
            and a.box.x1 < b.box.x0
            for a, b in itertools.pairwise(ordered)
        )
        if aligned >= 3:
            grid(page, lines)
            if not any(r.cell for r in lines):
                warnings["possible_columns"].append(num)
        # Preserve source order for grouped cards (label then value), not all labels first.
        if any(r.cell for r in lines):
            lines.sort(
                key=lambda r: (*r.cell[:2], r.box.y0) if r.cell else (r.box.y0, 0, 0)
            )
        for image in sorted(images, key=lambda r: r.box.y0):
            at = next(
                (i for i, r in enumerate(lines) if r.box.y0 > image.box.y0), len(lines)
            )
            lines.insert(at, image)
        rows.extend(lines)
    return rows, warnings


def mode(values):
    return Counter(values).most_common(1)[0][0]


def analyze(doc):
    if doc.needs_pass or not doc.permissions & pdf.PDF_PERM_COPY:
        raise ValueError("文件受保护，无法提取")
    # Stop before decoding or hashing large page images. A cover alone is not evidence.
    if not any(page.get_text("text", flags=0).strip() for page in doc):
        raise ValueError("未检测到可提取的文字，RePage 不支持纯扫描版 PDF。")
    rows, warnings = extract(doc)
    edge_pages = defaultdict(set)
    for r in rows:
        if r.edge:
            edge_pages[r.edge].add(r.page)
    # A repeated body line at the very top of the text area is not a running header.
    sizes = [r.size for r in rows if r.text and not r.edge]
    base = mode(sizes or [r.size for r in rows if r.text] or [1])

    def margin(r):
        return (
            r.edge
            and len(edge_pages[r.edge]) >= max(3, len(doc) * 0.4)
            and (
                r.size < base * 0.9
                or r.edge[0] <= 1
                or r.edge[0] >= 39
                or re.fullmatch(r"[\d /—-]+", r.text)
            )
        )

    removed = [r for r in rows if margin(r)]
    keep = [r for r in rows if not margin(r)]
    text = [r for r in keep if r.text]
    if not text:
        raise ValueError("过滤页眉页脚后未检测到正文，无法重排此 PDF。")
    for p in set(range(1, len(doc) + 1)) - {r.page for r in text}:
        warnings["no_text"].append(p)
    weights = Counter()
    for r in text:
        weights[r.size] += len(r.text)
    base = weights.most_common(1)[0][0]
    body = [r for r in text if r.size == base]
    left = median(r.box.x0 for r in body)
    right = sorted(r.box.x1 for r in body)[int(len(body) * 0.93)]
    gaps = [
        round((b.box.y0 - a.box.y0) / base, 1)
        for a, b in itertools.pairwise(keep)
        if a.page == b.page
        and a.size == b.size == base
        and 1 < (b.box.y0 - a.box.y0) / base < 5
    ]
    peaks = Counter(gaps).most_common()
    line, threshold = 1.5, 1.9
    if peaks:
        first = peaks[0][0]
        second = next(
            (v for v, n in peaks if abs(first - v) > 0.42 and n >= len(gaps) * 0.04),
            None,
        )
        if second:
            line = min(first, second)
            threshold = min(line * 1.35, (first + second) / 2)
        elif first < 2.2:
            line, threshold = first, first * 1.22
    info = {
        "pages": len(doc),
        "body_size": base,
        "line_pitch": round(line * base, 2),
        "paragraph_threshold": round(threshold * base, 2),
        "filtered_lines": len(removed),
        "filtered_pages": dict(Counter(r.page for r in removed)),
        "characters": sum(len("".join(r.text.split())) for r in text),
        "image_placements": len(keep) - len(text),
        "warnings": {k: sorted(set(v)) for k, v in warnings.items()},
    }
    blocks = structure(keep, base, left, right, threshold)
    if [id(r) for b in blocks for r in b.rows] != [id(r) for r in keep]:
        raise ValueError("来源行覆盖校验失败")
    info.update(
        images=sum(b.kind == "image" for b in blocks),
        headings=sum(b.kind == "h1" for b in blocks),
        blocks=len(blocks),
    )
    return blocks, info


CHAPTER = re.compile(
    r"^(?:第[零〇一二三四五六七八九十百千万\d]+[章节篇部卷回]|目录$|前言$|序言$|后记$)"
)
LIST = re.compile(r"^(?:[•●▪]|\d+[.)、]\s)")


def classify(r, base, left):
    if r.cell:
        return "cell"
    if not r.text:
        return "image"
    ratio = r.size / base
    if (ratio >= 1.45 and not re.match("[¥￥$]", r.text)) or (
        len(r.text) < 40
        and CHAPTER.match(r.text)
        and (ratio > 1 or len(r.text) < 6 or r.bold)
    ):
        return "h1"
    if ratio > 1.12 or (r.bold and len(r.text) < 25 and ratio >= 1):
        return "h2"
    if ratio < 0.83:
        return "label"
    if LIST.match(r.text):
        return "item"
    return "quote" if r.box.x0 - left > base and ratio < 1 else "p"


def continuation(a, b, kind, right, limit):
    if kind == "cell":
        return a.page == b.page and a.cell == b.cell
    if kind == "image":
        return (
            a.ref
            and a.ref == b.ref
            and b.page == a.page + 1
            and b.box.y0 < 0
            and abs(a.box.x0 - b.box.x0) < 1
            and abs(a.box.width - b.box.width) < 1
            and abs(a.box.height - b.box.height) < 1
            and a.box.y0 >= 0
        )
    if (
        a.size != b.size
        or abs(a.box.x0 - b.box.x0) > a.size * 0.65
        or LIST.match(b.text)
    ):
        return False
    gap = (b.box.y0 - a.box.y0) / a.size
    full = a.box.x1 >= right - a.size * 3
    if kind in ("h1", "h2"):
        return (
            a.page == b.page and 0.8 < gap < 1.65 and full and not CHAPTER.match(b.text)
        )
    if kind == "label":
        return False
    if b.page == a.page + 1:
        return (
            full or a.box.x1 >= right - a.size * 5 and kind == "quote"
        ) and not re.search("[。！？：；”」…]$", a.text)
    return (
        a.page == b.page
        and 0.65 < gap < limit
        and (full or a.box.width >= (right - a.box.x0) * 0.72)
    )


def structure(rows, base, left, right, limit):
    result = []
    for r in rows:
        kind = classify(r, base, left)
        prev = result[-1] if result else None
        if (
            prev
            and (kind == prev.kind or (prev.kind == "item" and kind == "p"))
            and continuation(prev.rows[-1], r, prev.kind, right, limit)
        ):
            prev.rows.append(r)
        else:
            result.append(Block(kind, [r]))
    return result
