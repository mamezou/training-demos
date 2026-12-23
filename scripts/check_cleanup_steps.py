#!/usr/bin/env python3
"""IaC のハンズオンの README に、作ったリソースを削除するコマンドがあるかを検査する。

標準ライブラリだけで動き、クラウドにも外部にも接続しない。

使い方:
    python3 scripts/check_cleanup_steps.py            # aws/、azure/、github/ を検査する
    python3 scripts/check_cleanup_steps.py PATH ...   # 指定したディレクトリだけを検査する

終了コード: 0 = 問題なし、1 = 削除手順の不足あり、2 = 検査できない(パスの誤りなど)

検査の内容:
    - IaC のファイルから見て最も近い README.md のコードブロックに、種類に応じた削除コマンドがある
          cdk.json                    cdk destroy (npm run aws:destroy でもよい)
          versions.tf                 terraform destroy
          *.bicep                     az group delete
          CloudFormation テンプレート   aws cloudformation delete-stack
    - Bicep で Recovery Services コンテナーを作る場合は、バックアップの停止とデータの削除、
      項目の状態の確認、コンテナーの削除、リソースグループの削除、残存確認がこの順に並んでいる

本文中のコマンドと、コードブロックのコメントは、手順として数えない。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Iterator, NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ("aws", "azure", "github")
SKIP_DIRS = {".git", ".terraform", ".venv", "cdk.out", "dist", "node_modules", "__pycache__"}

DELETE_COMMANDS = {
    "CDK": ("cdk destroy", re.compile(r"\bcdk destroy\b|\bnpm run aws:destroy\b")),
    "Terraform": ("terraform destroy", re.compile(r"\bterraform (?:-chdir=\S+ )?destroy\b")),
    "Bicep": ("az group delete", re.compile(r"\baz group delete\b")),
    "CloudFormation": ("aws cloudformation delete-stack",
                       re.compile(r"\baws cloudformation delete-stack\b")),
}

# リソースグループを先に消すと、バックアップの残ったコンテナーが原因で失敗する
VAULT_STEPS = (
    ("az backup protection disable (--delete-backup-data true 付き)",
     re.compile(r"\baz backup protection disable\b.*--delete-backup-data true\b")),
    ("az backup item list", re.compile(r"\baz backup item list\b")),
    ("az backup vault delete", re.compile(r"\baz backup vault delete\b")),
    ("az group delete", re.compile(r"\baz group delete\b")),
    ("az group exists", re.compile(r"\baz group exists\b")),
)


class Lab(NamedTuple):
    source: Path
    kind: str
    has_vault: bool


def code_commands(markdown: str) -> list[str]:
    """コードブロックの中のコマンドを、行継続をつなぎ、コメントを除いて返す。"""
    lines = []
    fence = ""
    for line in markdown.splitlines():
        marker = re.match(r"\s*(`{3,}|~{3,})(.*)", line)
        if not fence:
            if marker:
                fence = marker[1]
        elif marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = ""
            lines.append("")
        else:
            lines.append(line)
    joined = re.sub(r"\\\n\s*", " ", "\n".join(lines))
    commands = (re.sub(r"(?:^|\s)#.*", "", line).strip() for line in joined.splitlines())
    return [command for command in commands if command]


def classify(path: Path) -> Lab | None:
    if path.name == "cdk.json":
        return Lab(path, "CDK", False)
    if path.name == "versions.tf":
        return Lab(path, "Terraform", False)
    if path.suffix == ".bicep":
        text = path.read_text(encoding="utf-8")
        return Lab(path, "Bicep", "'Microsoft.RecoveryServices/vaults@" in text)
    if path.suffix in (".yaml", ".yml"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^(?:AWSTemplateFormatVersion|Resources):", text, re.M):
            return Lab(path, "CloudFormation", False)
    return None


def iter_labs(target: Path) -> Iterator[Lab]:
    for directory, subdirs, names in os.walk(target):
        subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
        for name in sorted(names):
            lab = classify(Path(directory, name))
            if lab:
                yield lab


def nearest_readme(source: Path, root: Path) -> Path | None:
    """source のディレクトリから上へ README.md を探す。root 自体の README は対象にしない。"""
    for directory in source.parents:
        if directory == root:
            break
        if (directory / "README.md").is_file():
            return directory / "README.md"
    return None


def find_problems(lab: Lab, readme: str) -> list[str]:
    commands = code_commands(readme)
    label, pattern = DELETE_COMMANDS[lab.kind]
    if not any(pattern.search(command) for command in commands):
        return [f"{lab.kind} の削除コマンド `{label}` がコードブロックにない"]
    if lab.has_vault:
        position = 0
        for label, pattern in VAULT_STEPS:
            found = next((i for i in range(position, len(commands))
                          if pattern.search(commands[i])), None)
            if found is None:
                return [f"Recovery Services コンテナーの削除手順で `{label}` がないか、順序が違う"]
            position = found + 1
    return []


def check(targets: list[Path], root: Path = REPO_ROOT) -> tuple[list[str], int]:
    """問題の一覧と、検査した IaC ファイルの数を返す。"""
    root = root.resolve()
    problems = []
    count = 0
    for target in targets:
        for lab in iter_labs(target.resolve()):
            count += 1
            readme = nearest_readme(lab.source, root)
            if readme is None:
                problems.append(f"{os.path.relpath(lab.source, root)}: 対応する README.md がない")
                continue
            for problem in find_problems(lab, readme.read_text(encoding="utf-8")):
                problems.append(f"{os.path.relpath(readme, root)}: {problem}")
    return list(dict.fromkeys(problems)), count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ハンズオンの削除手順を検査する")
    parser.add_argument("paths", nargs="*", type=Path,
                        help="検査するディレクトリ(省略時は aws、azure、github)")
    args = parser.parse_args(argv)

    targets = args.paths or [REPO_ROOT / name for name in DEFAULT_TARGETS]
    missing = [str(path) for path in targets if not path.is_dir()]
    if missing:
        print("ディレクトリが見つかりません: " + ", ".join(missing), file=sys.stderr)
        return 2
    problems, count = check(targets)
    if not count:
        print("検査対象の IaC ファイルがありません", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem)
    print(f"IaC {count} ファイルを検査: 削除手順の問題 {len(problems)} 件")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
