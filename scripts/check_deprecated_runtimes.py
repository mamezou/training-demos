#!/usr/bin/env python3
"""AWS / Azure ハンズオンの IaC と README に残る、非推奨ランタイムの表記を検出する。

標準ライブラリだけで動き、クラウドにも外部にも接続しない。認証情報やアカウント ID も要らない。

使い方:
    python3 scripts/check_deprecated_runtimes.py              # aws/ と azure/ を検査する
    python3 scripts/check_deprecated_runtimes.py PATH ...     # 指定したパスだけを検査する
    python3 scripts/check_deprecated_runtimes.py --self-test  # 単体テストを実行する
    CHECK_REPOSITORY=1 python3 scripts/check_deprecated_runtimes.py --self-test
                                        # 単体テストに加えて、リポジトリの現状も検査する

終了コード: 0 = 検出なし、1 = 非推奨の表記あり、2 = 検査できない(パスの誤りなど)

検出対象と許容バージョン(2026-12 時点):
    Python   3.11 以上を許容 (3.10 は 2026-10 に終了)
    Node.js  22 以上を許容。ただし短期サポートの 23 と 25 は終了済み (20 は 2026-04 に終了)
    .NET     10 以上を許容 (8 と 9 は 2026-11 に終了)。.NET Framework 4.x は判定しない

検査しないもの:
    - 上の 3 つ以外のランタイム(PHP、Java など)
    - lockfile と tsconfig、@types/node と ts-node の版(実行環境の版ではない)
    - 名前と版が別の行に分かれた指定(runtime_name と runtime_version など)
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Iterator, NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ("aws", "azure")

# 許容する最小バージョン。サポート期限が来たら、ここと冒頭の説明を更新する。
# 参考:
#   https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html
#   https://learn.microsoft.com/azure/azure-functions/supported-languages
MINIMUM = {"Python": (3, 11), "Node.js": (22,), ".NET": (10,)}
# 最小バージョン以上でも、サポートが終了しているもの
ENDED = {"Node.js": {(23,), (25,)}}
# .NET Framework 4.x は .NET とは別の製品なので判定しない
NOT_JUDGED = {".NET": {(4,)}}

SCAN_SUFFIXES = {
    ".bicep", ".csproj", ".dockerfile", ".js", ".json", ".md", ".mjs", ".ps1",
    ".py", ".sh", ".tf", ".tfvars", ".toml", ".ts", ".yaml", ".yml",
}
# 版だけを書くファイル
VERSION_FILES = {".nvmrc": "Node.js", ".node-version": "Node.js", ".python-version": "Python"}
SKIP_DIRS = {".git", ".terraform", ".venv", "cdk.out", "dist", "node_modules", "__pycache__"}
SKIP_FILES = {"package-lock.json", "npm-shrinkwrap.json"}

# 名前と版の間に入る記号。例: python:3.9 / "node": ">=18" / PYTHON|3.9 / Node.js (v18
_SEP = r"""[ \t:=|_("'`~^<>\[v-]{0,8}"""
_VERSION_WORD = r"(?:[ _-]*(?:default[ _-]*)?version)?"

PATTERNS = (
    ("Python", re.compile(
        rf"(?<![A-Za-z0-9])python{_VERSION_WORD}{_SEP}(\d)[._](\d{{1,2}})(?!\d)", re.I)),
    # 1 桁の版は 4 から 9 まで。クラスターのノードを指す node-4、node-12 や「Node 10 台」は除く。
    # node_18.x のように .x が続くもの(NodeSource のリポジトリ名など)は版として扱う
    ("Node.js", re.compile(
        r"(?<![A-Za-z0-9])(?<!types/)(?<!tsconfig/)(?<!ts-)"
        rf"node(?:\.?js)?{_VERSION_WORD}{_SEP}"
        r"((?<=nodejs)\d{1,2}|(?:\d{2}|[4-9])(?=\.x)"
        r"|(?<!node[-_])(?:\d{2}|[4-9])(?! ?[台個つ]))(?!\d)", re.I)),
    (".NET", re.compile(
        r"(?:(?<![A-Za-z0-9])(?:dotnet|\.net)|asp\.net)"
        r"(?:[ _-]?(?:core|isolated|sdk|runtime))*(?:/[a-z/-]+)?"
        rf"{_VERSION_WORD}{_SEP}(\d{{1,2}})(?!\d)", re.I)),
    # csproj などのターゲットフレームワーク。例: net6.0 / netcoreapp3.1
    (".NET", re.compile(r"(?<![\w.])net(?:coreapp)?(\d{1,2})\.\d(?![\d.])", re.I)),
)


class Allowed(NamedTuple):
    path: str
    pattern: re.Pattern[str]
    reason: str


# 古い版への言及が正しい箇所。pattern は行頭から照合し、グループ 1 と範囲が完全に一致する表記
# だけを除外する。同じ行のほかの表記は、同じ版であっても検査する。
ALLOWED = (
    Allowed("aws/architecting-on-aws/redis-demo/README.md",
            re.compile(r"2022 年版 \((Node 14) / "), "移行前の構成の説明"),
    Allowed("aws/architecting-on-aws/redis-demo/docs/MIGRATION.md",
            re.compile(r"\| (Node 14)、CommonJS "), "移行前後の比較表"),
    Allowed("aws/architecting-on-aws/redis-demo/docs/SOURCES.md",
            re.compile(r"\| AL2023 の Node\.js は `(nodejs20)` / `nodejs22` / "),
            "AL2023 が提供するパッケージの一覧"),
)


class Finding(NamedTuple):
    path: str
    line: int
    runtime: str
    text: str


def is_deprecated(runtime: str, version: tuple[int, ...]) -> bool:
    if version in NOT_JUDGED.get(runtime, ()):
        return False
    return version < MINIMUM[runtime] or version in ENDED.get(runtime, ())


def allowed_text(runtime: str) -> str:
    text = ".".join(map(str, MINIMUM[runtime])) + " 以上"
    ended = sorted(ENDED.get(runtime, ()))
    if ended:
        text += "(" + "、".join(".".join(map(str, v)) for v in ended) + " を除く)"
    return text


def find_in_text(text: str, path: str) -> list[Finding]:
    """1 ファイル分の文字列を検査する。path はリポジトリのルートからの相対パス。"""
    findings = []
    version_runtime = VERSION_FILES.get(Path(path).name)
    allowed = [entry.pattern for entry in ALLOWED if entry.path == path]
    for number, line in enumerate(text.splitlines(), 1):
        if version_runtime:
            parts = len(MINIMUM[version_runtime])
            match = re.match(r"\s*v?(\d+(?:\.\d+)*)", line)
            if match:
                version = tuple(int(n) for n in match[1].split("."))[:parts]
                if len(version) == parts and is_deprecated(version_runtime, version):
                    findings.append(Finding(path, number, version_runtime, line.strip()))
            continue
        # ALLOWED のグループ 1 は表記そのもの(例: "Node 14")なので、
        # PATTERNS の一致全体(版の数字だけのグループ 1 ではない)と比べる
        allowed_notations = {found.span(1) for p in allowed if (found := p.match(line))}
        for runtime, pattern in PATTERNS:
            for match in pattern.finditer(line):
                if match.span() in allowed_notations:
                    continue
                if is_deprecated(runtime, tuple(int(n) for n in match.groups())):
                    findings.append(Finding(path, number, runtime, match[0]))
    return findings


def is_target(path: Path) -> bool:
    name = path.name
    if name in SKIP_FILES or (name.startswith("tsconfig") and name.endswith(".json")):
        return False
    return (
        name in VERSION_FILES
        or name.startswith("Dockerfile")
        or path.suffix.lower() in SCAN_SUFFIXES
    )


def iter_files(target: Path) -> Iterator[Path]:
    if target.is_file():
        if is_target(target):
            yield target
        return
    for directory, subdirs, names in os.walk(target):
        subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(directory, name)
            if path.is_file() and is_target(path):
                yield path


def scan(targets: list[Path], root: Path = REPO_ROOT) -> tuple[list[Finding], int]:
    """検出結果と、検査したファイルの数を返す。"""
    findings = []
    files = sorted({path.resolve() for target in targets for path in iter_files(target)})
    for path in files:
        try:
            shown = path.relative_to(root.resolve()).as_posix()
        except ValueError:
            shown = path.as_posix()
        findings += find_in_text(path.read_text(encoding="utf-8", errors="replace"), shown)
    return findings, len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="非推奨ランタイムの表記を検出する")
    parser.add_argument("paths", nargs="*", type=Path, help="検査するパス(省略時は aws と azure)")
    parser.add_argument("--self-test", action="store_true", help="単体テストを実行する")
    args = parser.parse_args(argv)

    if args.self_test:
        load = unittest.defaultTestLoader.loadTestsFromTestCase
        suite = unittest.TestSuite([load(DeprecatedRuntimeTest), load(RepositoryStateTest)])
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1

    targets = args.paths or [REPO_ROOT / name for name in DEFAULT_TARGETS]
    missing = [str(path) for path in targets if not path.exists()]
    if missing:
        print("パスが見つかりません: " + ", ".join(missing), file=sys.stderr)
        return 2
    findings, count = scan(targets)
    if not count:
        print("検査対象のファイルがありません", file=sys.stderr)
        return 2
    for item in findings:
        print(f"{item.path}:{item.line}: 非推奨の {item.runtime} 表記 '{item.text}'"
              f" (許容: {allowed_text(item.runtime)})")
    print(f"{count} ファイルを検査: 非推奨の表記 {len(findings)} 件")
    return 1 if findings else 0


class DeprecatedRuntimeTest(unittest.TestCase):
    DEPRECATED = {
        "Python": (
            "Runtime: python3.8", "runtime = \"python3.9\"", "lambda.Runtime.PYTHON_3_9",
            "FROM public.ecr.aws/docker/library/python:3.10-slim", "linuxFxVersion: 'PYTHON|3.9'",
            "python_version = \"3.9\"", "- Python 3.9以上", "python2.7",
        ),
        "Node.js": (
            "Runtime: nodejs14.x", "Runtime: nodejs8.10", "lambda.Runtime.NODEJS_16_X",
            "FROM node:18-alpine", "linuxFxVersion: 'NODE|20-lts'", "\"node\": \">=18\"",
            "WEBSITE_NODE_DEFAULT_VERSION = \"~16\"", "- Node.js 18以上",
            "- Node.js (v18以降推奨)", "Runtime: nodejs23.x",
            "- Node 8", "- node 6 以上", "- Node.js 8.10", "FROM node:8-alpine", "Node v4.9.1",
            "\"node\": \">=6\"", "lambda.Runtime.NODEJS_8_10_X",
            "- Node 10", "- Node 12 以上", "FROM node:10-alpine", "Runtime: nodejs12.x",
            "https://deb.nodesource.com/node_18.x", "node-v18.20.0-linux-x64.tar.xz",
        ),
        ".NET": (
            "Runtime: dotnet6", "Runtime: dotnetcore3.1", "lambda.Runtime.DOTNET_8",
            "FROM mcr.microsoft.com/dotnet/aspnet:6.0", "linuxFxVersion: 'DOTNET-ISOLATED|8.0'",
            "dotnet_version = \"v6.0\"", "- .NET 6 SDK", "ASP.NET Core 6.0",
            "<TargetFramework>net6.0</TargetFramework>",
        ),
    }
    SUPPORTED = (
        "Runtime: python3.11", "lambda.Runtime.PYTHON_3_13", "FROM python:3.14-slim",
        "Runtime: nodejs22.x", "lambda.Runtime.NODEJS_24_X", "- Node.js 22以上", "NODE|24-lts",
        "Runtime: dotnet10", "FROM mcr.microsoft.com/dotnet/sdk:10.0", "- .NET 10",
        "<TargetFramework>net10.0</TargetFramework>",
    )
    UNRELATED = (
        "python3 -m http.server 80", "python-multipart==0.0.6", "\"@types/node\": \"20.9.0\"",
        "\"ts-node\": \"^10.9.2\"", "uses: actions/setup-node@v7", "クライアント (Node) は 1 接続",
        "https://example.net/10", ".NET Framework 4.8", "subnet6.0", "dotnet --version",
        "Node 1 と Node 2", "node-4", "node_5", "Node 4 台", "Node 6台",
        "Node 10 台", "Node 12台", "Node 16 個", "Node 20 つ", "Node 40 台",
        "node-10", "node-12", "node_18", "Node-14", "node-12.example.internal",
    )

    def run_main(self, files: dict[str, str]) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as directory:
            for name, text in files.items():
                path = Path(directory, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = main([directory])
        return code, output.getvalue()

    def test_deprecated_notations_are_found(self) -> None:
        for runtime, lines in self.DEPRECATED.items():
            for line in lines:
                with self.subTest(line=line):
                    found = find_in_text(line, "sample.md")
                    self.assertEqual([f.runtime for f in found], [runtime])

    def test_supported_and_unrelated_notations_pass(self) -> None:
        for line in self.SUPPORTED + self.UNRELATED:
            with self.subTest(line=line):
                self.assertEqual(find_in_text(line, "sample.md"), [])

    def test_version_files(self) -> None:
        for name, text, count in (
            (".nvmrc", "18\n", 1), (".nvmrc", "v22.13.0\n", 0), (".nvmrc", "lts/*\n", 0),
            (".python-version", "3.9.18\n", 1), (".python-version", "3.13\n", 0),
        ):
            with self.subTest(name=name, text=text):
                self.assertEqual(len(find_in_text(text, name)), count)

    def test_exit_code_with_deprecated_sample(self) -> None:
        code, output = self.run_main({
            "template.yaml": "Properties:\n  Runtime: python3.8\n",
            "README.md": "- Node.js 22以上\n",
        })
        self.assertEqual(code, 1)
        self.assertIn("template.yaml:2:", output)
        self.assertNotIn("README.md", output)

    def test_exit_code_with_supported_sample(self) -> None:
        code, output = self.run_main({"template.yaml": "\n".join(self.SUPPORTED)})
        self.assertEqual(code, 0, output)

    def test_generated_files_are_skipped(self) -> None:
        code, output = self.run_main({
            "main.tf": "runtime = \"nodejs22.x\"\n",
            "package-lock.json": "\"node\": \">=14\"\n",
            "node_modules/a/README.md": "Node.js 14\n",
        })
        self.assertEqual(code, 0, output)

    def test_nothing_to_scan_is_an_error(self) -> None:
        self.assertEqual(self.run_main({})[0], 2)

    def test_version_boundaries(self) -> None:
        for runtime, version, expected in (
            ("Python", (3, 10), True), ("Python", (3, 11), False),
            ("Node.js", (21,), True), ("Node.js", (22,), False), ("Node.js", (23,), True),
            ("Node.js", (24,), False), ("Node.js", (25,), True), ("Node.js", (26,), False),
            (".NET", (9,), True), (".NET", (10,), False), (".NET", (4,), False),
        ):
            with self.subTest(runtime=runtime, version=version):
                self.assertEqual(is_deprecated(runtime, version), expected)

    def test_target_files(self) -> None:
        for name, expected in (
            ("app.csproj", True), ("web.dockerfile", True), ("Dockerfile", True),
            ("main.tf", True), (".nvmrc", True),
            ("tsconfig.json", False), ("package-lock.json", False), ("diagram.png", False),
        ):
            with self.subTest(name=name):
                self.assertEqual(is_target(Path(name)), expected)

    def test_allowed_pattern_hides_only_its_own_notation(self) -> None:
        path = "aws/architecting-on-aws/redis-demo/README.md"
        line = "2022 年版 (Node 14 / redis 6) からの変更点"
        for text, shown, expected in (
            (line, path, []),
            (line, "other.md", ["Node 14"]),
            # 許容した表記の後ろに続く、別の表記(許容バージョンの境界の前後と、同じ版)
            (line + "。Node.js 21", path, ["Node.js 21"]),
            (line + "。Node.js 22", path, []),
            (line + "。Node 14", path, ["Node 14"]),
            (line + "。" + line, path, ["Node 14"]),
            # 行頭以外に現れた場合は許容しない
            ("手順: " + line, path, ["Node 14"]),
            ("Node 14 が必要。" + line, path, ["Node 14", "Node 14"]),
        ):
            with self.subTest(text=text, path=shown):
                self.assertEqual([f.text for f in find_in_text(text, shown)], expected)


@unittest.skipUnless(os.environ.get("CHECK_REPOSITORY") == "1",
                     "リポジトリの現状の検査。CHECK_REPOSITORY=1 で実行する")
class RepositoryStateTest(unittest.TestCase):
    """失敗した場合の原因は、検出ロジックではなくリポジトリ内の表記か ALLOWED の古さにある。"""

    def test_allowed_entries_still_exist(self) -> None:
        for entry in ALLOWED:
            with self.subTest(path=entry.path):
                lines = (REPO_ROOT / entry.path).read_text(encoding="utf-8").splitlines()
                self.assertTrue(any(entry.pattern.match(line) for line in lines))

    def test_repository_has_no_deprecated_notation(self) -> None:
        findings, count = scan([REPO_ROOT / name for name in DEFAULT_TARGETS])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    sys.exit(main())
