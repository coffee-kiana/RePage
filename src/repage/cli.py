import argparse
import json
import sys
from pathlib import Path

import pymupdf as pdf

from .epub import convert
from .layout import analyze


def main(argv=None):
    parser = argparse.ArgumentParser(prog="repage", description="单栏中文 PDF 本地重排")
    subs = parser.add_subparsers(dest="action", required=True)
    for action in ("inspect", "convert"):
        p = subs.add_parser(action)
        p.add_argument("input", type=Path)
        p.add_argument("--report", type=Path, help="写入新 JSON 文件，不覆盖已有文件")
        if action == "convert":
            p.add_argument("--out", type=Path, default=Path("output"))
            p.add_argument("--format", choices=["epub"], default="epub")
            p.add_argument(
                "--accept-review", action="store_true", help="已核对风险页，允许继续"
            )
    args = parser.parse_args(argv)
    try:
        if args.report and (
            args.report.exists() or args.report.suffix.lower() != ".json"
        ):
            raise ValueError("请指定未使用的 .json 报告路径")
        with pdf.open(str(args.input)) as doc:
            if not doc.is_pdf:
                raise ValueError("请输入 PDF")
            blocks, info = analyze(doc)
            pending = bool(info["warnings"]) and not getattr(
                args, "accept_review", False
            )
            if args.action == "convert" and not pending:
                path, nodes = convert(doc, blocks, args.out)
                info.update(navigation=nodes, verified=True)
                print("已生成：", path, file=sys.stderr)
            report = json.dumps(info, ensure_ascii=False, indent=2)
            if args.report:
                with args.report.open("x", encoding="utf8") as handle:
                    handle.write(report + "\n")
            print(report)
            if pending:
                print(
                    "请复核 warnings 所列页面，确认后用 convert --accept-review 继续。",
                    file=sys.stderr,
                )
                return 2
        return 0
    except (OSError, RuntimeError, ValueError, SyntaxError, pdf.FileDataError) as exc:
        print("处理失败：", exc, file=sys.stderr)
        return 1
