#!/usr/bin/env python3
"""将一个专用流程技能及其依赖封装为可移植的 ZIP。"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
import zlib


DOCUMENT = "references/workflow.md"
MINDMAP = "references/mindmap.svg"
IGNORED = {
    ".DS_Store", ".git", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "Thumbs.db", "__MACOSX", "__pycache__", "desktop.ini",
}


def add_tree(archive, path, parent):
    if path.is_symlink():
        raise ValueError(f"请将符号链接换为实际文件或目录，再打包：{path}")
    if not (path.is_file() or path.is_dir()):
        raise ValueError(f"无法打包该路径：{path}")
    archive.write(path, path.relative_to(parent))
    if path.is_dir():
        for child in sorted(path.iterdir()):
            if child.name in IGNORED or child.name.startswith("._") or child.suffix in {".pyc", ".pyo"}:
                continue
            add_tree(archive, child, parent)


def validate(archive, name):
    for required in ("SKILL.md", DOCUMENT, MINDMAP):
        member = f"{name}/{required}"
        try:
            contents = archive.read(member)
        except KeyError:
            raise ValueError(f"缺少必需文件：{required}") from None
        if not contents.strip():
            raise ValueError(f"必需文件为空：{required}")
        if required == MINDMAP:
            if ET.fromstring(contents).tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
                raise ValueError(f"根元素须为 svg：{required}")


def manifest(path):
    """按解压后的路径和内容比对，忽略 ZIP 编码和时间戳差异。"""
    files = {}
    directories = set()
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            if stat.S_ISLNK(entry.external_attr >> 16) or entry.filename in files:
                raise ValueError("包中存在符号链接或重复文件")
            member = Path(entry.filename)
            directories.update(parent.as_posix() for parent in member.parents)
            if entry.is_dir():
                directories.add(member.as_posix())
                continue
            digest = hashlib.sha256()
            with archive.open(entry) as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            files[entry.filename] = digest.digest()
    return files, directories


def package(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"需要实际存在的技能目录：{root}")
    if len(root.name) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", root.name):
        raise ValueError(f"技能目录名须为最多 64 个字符的小写 kebab-case：{root.name}")
    target = root.with_suffix(".zip")
    with TemporaryDirectory(dir=root.parent) as staging:
        candidate = Path(staging) / target.name
        with ZipFile(candidate, "w", ZIP_DEFLATED, strict_timestamps=False) as archive:
            add_tree(archive, root, root.parent)
            validate(archive, root.name)
        try:
            os.link(candidate, target)  # 仅当目标尚不存在时原子发布。
        except FileExistsError:
            try:
                same = (target.is_file() and not target.is_symlink()
                        and manifest(target) == manifest(candidate))
            except (BadZipFile, ValueError, RuntimeError, OSError, EOFError, zlib.error):
                same = False
            if not same:
                raise ValueError(
                    f"现有包与本次内容不同或无法核验：{target}。"
                    f"请新建版本目录，在其中以原技能名打包修订版（如 v2/{root.name}）。"
                ) from None
    return target, root / DOCUMENT, root / MINDMAP


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_dir", type=Path, help="专用流程技能目录")
    args = parser.parse_args()
    try:
        for result in package(args.skill_dir.expanduser().absolute()):
            print(result)
    except (ValueError, OSError, ET.ParseError, BadZipFile) as error:
        parser.exit(1, f"{error}\n")
