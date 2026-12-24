#!/usr/bin/env python3
"""Print the current version's changelog body for inclusion in client packages."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def current_release(version: str, changelog: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("VERSION 不是有效的语义化版本号")
    headings = list(re.finditer(r"(?m)^## (.+?)\s*$", changelog))
    matches = [i for i, heading in enumerate(headings)
               if re.match(rf"(?:{re.escape(version)}(?=\s|$)|\[{re.escape(version)}\]\([^\n)]*\))", heading.group(1))]
    if len(matches) != 1:
        raise ValueError(f"CHANGELOG.md 中找不到唯一的 {version} 版本日志")
    i = matches[0]
    body = changelog[headings[i].end():headings[i + 1].start() if i + 1 < len(headings) else len(changelog)].strip()
    if not body:
        raise ValueError(f"{version} 版本日志为空")
    return body


def main() -> int:
    try:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        print(current_release(version, changelog))
    except (OSError, ValueError) as error:
        print(f"无法生成当前版本更新日志：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
