#!/usr/bin/env python3
"""列出指定目录内的普通 Git 工作副本及其版本。"""

import argparse
import os
from pathlib import Path
import subprocess
import sys


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return result.stdout.strip() if result.returncode == 0 else ""


def list_projects(root):
    found = False
    for directory, dirs, files in os.walk(root):
        repo = Path(directory)
        if (repo / ".catalog.lock").is_file():
            dirs.clear()
            continue
        has_marker = ".git" in dirs or ".git" in files
        dirs[:] = sorted(d for d in dirs if d not in {".git", "node_modules", ".venv", "__pycache__"})
        if not has_marker or git(repo, "rev-parse", "--is-inside-work-tree") != "true":
            continue
        branch = git(repo, "symbolic-ref", "--short", "HEAD") or "游离 HEAD"
        commit = git(repo, "rev-parse", "--short", "--verify", "HEAD") or "尚无提交"
        tags = git(repo, "tag", "--list", "--sort=-version:refname", "--sort=-creatordate").splitlines()
        print(f"{repo}\n  {branch} · {commit} · 最近标签 {tags[0] if tags else '无'}")
        found = True
    if not found:
        print("该目录内未发现 Git 工作副本。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="存放项目的父目录")
    root = parser.parse_args().root.expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"无法读取目录：{root}")
    list_projects(root)
