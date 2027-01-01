"""azure/az104/blob-data-protection-bicep の教材の整合性テスト。

標準ライブラリだけで動き、Azure には接続しない。
Bicep の構文は `az bicep build --file main.bicep --stdout` で別に確かめる。
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import check_azure_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "azure" / "az104" / "blob-data-protection-bicep"
LAB_LINK = "azure/az104/blob-data-protection-bicep/"
EXPECTED_FILES = {"README.md", "main.bicep", "architecture.drawio", "verify.sh", "cleanup.sh"}

GUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
# 組み込みロール Storage Blob Data Owner。全テナント共通の公開値
PUBLIC_GUIDS = {"b7e6dc6d-f1e8-4753-8033-0f276bb0955b"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not match:
        raise AssertionError(f"見出しがありません: {heading}")
    return match[1]


class BlobDataProtectionLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = read(LAB / "README.md")
        cls.bicep = read(LAB / "main.bicep")
        cls.verify = read(LAB / "verify.sh")
        cls.cleanup = read(LAB / "cleanup.sh")
        cls.blocks = re.findall(r"^```bash\n(.*?)^```", cls.readme, re.M | re.S)

    def test_expected_files_exist(self) -> None:
        self.assertLessEqual(EXPECTED_FILES, {path.name for path in LAB.iterdir()})

    def test_bicep_has_required_security_settings(self) -> None:
        for setting in (
            "allowSharedKeyAccess: false", "allowBlobPublicAccess: false",
            "supportsHttpsTrafficOnly: true", "minimumTlsVersion: 'TLS1_2'",
            "isVersioningEnabled: true", "publicAccess: 'None'",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, self.bicep)
        for policy in ("deleteRetentionPolicy", "containerDeleteRetentionPolicy"):
            with self.subTest(policy=policy):
                self.assertRegex(
                    self.bicep,
                    rf"\b{policy}: {{\s+enabled: true\s+days: softDeleteRetentionDays")
        self.assertEqual(self.bicep.count("{"), self.bicep.count("}"))

    def test_lifecycle_rules_match_readme_and_verify(self) -> None:
        rules = re.findall(r"name: '([\w-]+)'\s+enabled: true\s+type: 'Lifecycle'", self.bicep)
        self.assertEqual(rules, ["tier-reports", "delete-old-versions"])
        for rule in rules:
            self.assertIn(f"`{rule}`", self.readme)
            self.assertIn(rule, self.verify)
        for action, days in (("tierToCool", 30), ("tierToCold", 90), ("tierToArchive", 180)):
            with self.subTest(action=action):
                self.assertRegex(
                    self.bicep, rf"{action}: {{\s+daysAfterModificationGreaterThan: {days}\b")
        self.assertIn("30日でクール、90日でコールド、180日でアーカイブ", self.readme)
        lifecycle = section(self.readme, "ライフサイクル管理とアクセス層")
        self.assertIn("すぐには実行されません", lifecycle)
        self.assertIn("最大24時間", lifecycle)
        self.assertIn("az storage account management-policy show", lifecycle)
        for tier in ("Cool", "Archive"):
            self.assertIn(f"--tier {tier} ", lifecycle)

    def test_parameters_and_outputs_match(self) -> None:
        for name in re.findall(r"^param (\w+) ", self.bicep, re.M):
            with self.subTest(parameter=name):
                self.assertIn(f"`{name}`", self.readme)
        defined = set(re.findall(r"^output (\w+) ", self.bicep, re.M))
        for name, text in (("README.md", self.readme), ("verify.sh", self.verify)):
            with self.subTest(file=name):
                used = set(re.findall(r"\$\(output (\w+)\)", text))
                self.assertTrue(used)
                self.assertLessEqual(used, defined)

    def test_readme_has_required_sections_in_order(self) -> None:
        headings = re.findall(r"^## (.+)$", self.readme, re.M)
        expected = ["学習目標", "シナリオ", "構成", "前提条件", "構築手順", "誤操作からの復旧",
                    "ライフサイクル管理とアクセス層", "ユーザー委任SASでの共有", "確認問題",
                    "トラブルシュート", "削除", "参考"]
        self.assertEqual(headings, expected)
        self.assertIn("### 必要なRBACロール", self.readme)
        self.assertIn("### 課金の目安", self.readme)

    def test_every_step_has_expected_result(self) -> None:
        steps = re.findall(r"^### (\d+)\. [^\n]+\n(.*?)(?=^#{2,3} |\Z)", self.readme, re.M | re.S)
        self.assertEqual([int(number) for number, _ in steps], list(range(1, 15)))
        for number, body in steps:
            with self.subTest(step=number):
                self.assertIn("**期待結果**", body)
                self.assertIn("```bash\n", body)

    def test_recovery_and_sas_exercises(self) -> None:
        recovery = section(self.readme, "誤操作からの復旧")
        for command in ("az storage blob undelete", "az storage container restore",
                        'promote "$REPORT" "$PREVIOUS"', "versionid=$MINUTES_VERSION"):
            with self.subTest(command=command):
                self.assertIn(command, recovery)
        sharing = section(self.readme, "ユーザー委任SASでの共有")
        for text in ("--as-user", "--https-only", "AuthenticationFailed",
                     "AuthorizationPermissionMismatch", "revoke-delegation-keys"):
            with self.subTest(text=text):
                self.assertIn(text, sharing)

    def test_data_commands_use_entra_authentication(self) -> None:
        commands = check_azure_cleanup_steps.code_commands(self.readme)
        data = [c for c in commands if re.search(r"\baz storage (?:blob|container) ", c)]
        self.assertGreater(len(data), 10)
        for command in data:
            with self.subTest(command=command):
                self.assertRegex(command, r"--auth-mode (?:login|key)\b")
        self.assertEqual(sum("--auth-mode key" in c for c in data), 1)

    def test_shell_syntax(self) -> None:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not installed")
        self.assertGreater(len(self.blocks), 20)
        for index, script in enumerate([self.verify, self.cleanup, *self.blocks]):
            with self.subTest(script=index):
                result = subprocess.run(
                    [bash, "-n"], input=script, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_shell_variables_are_defined(self) -> None:
        code = "\n".join(self.blocks)
        used = set(re.findall(r"\$\{?([A-Z][A-Z_]+)", code))
        defined = set(re.findall(r"^([A-Z][A-Z_]+)=", code, re.M))
        self.assertEqual(used - defined, set())

    def test_cleanup_targets_the_group_created_in_the_steps(self) -> None:
        created = re.search(r'^RG=(\S+)\naz group create -n "\$RG".*--tags lab=(\S+)',
                            self.readme, re.M)
        self.assertIsNotNone(created)
        group, tag = created.groups()
        cleanup = section(self.readme, "削除")
        self.assertIn(f"RG={group}\n", cleanup)
        for script in (self.verify, self.cleanup):
            self.assertIn(f'RG="${{1:-{group}}}"', script)
        self.assertIn(f"LAB_TAG={tag}\n", self.cleanup)
        self.assertIn(f"lab: '{tag}'", self.bicep)
        for text in (cleanup, self.cleanup):
            self.assertIn('az group delete -n "$RG" --yes', text)
            self.assertIn('az group exists -n "$RG"', text)
        # タグと入力の確認より前に削除しない
        self.assertLess(self.cleanup.index('"$ANSWER" != "$RG"'),
                        self.cleanup.index("az group delete"))
        self.assertEqual(check_azure_cleanup_steps.check([LAB]), ([], 1))

    def test_diagram(self) -> None:
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            keys = ("parent", "source", "target") if cell.get("edge") == "1" else ("parent",)
            for key in keys:
                if cell.get("id") != "0":
                    with self.subTest(cell=cell.get("id"), key=key):
                        self.assertIn(cell.get(key), ids)
        diagram = "\n".join(html.unescape(cell.get("value", "")) for cell in cells)
        for label in ("documents", "project-2026", "バージョニング", "Blob の論理削除",
                      "コンテナーの論理削除", "ライフサイクル管理", "ユーザー委任 SAS"):
            with self.subTest(label=label):
                self.assertIn(label, diagram)

    def test_catalog_and_links(self) -> None:
        rows = [row for row in read(REPO_ROOT / "README.md").splitlines()
                if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**低額**", rows[0])
        self.assertIn("(blob-data-protection-bicep/)", read(LAB.parent / "README.md"))
        for link in re.findall(r"\]\(([^)#\s]+)", self.readme):
            if "://" not in link:
                with self.subTest(link=link):
                    self.assertTrue((LAB / link).exists())

    def test_no_account_information_or_unfinished_text(self) -> None:
        for name in sorted(EXPECTED_FILES):
            with self.subTest(file=name):
                text = read(LAB / name)
                self.assertEqual(set(GUID.findall(text)) - PUBLIC_GUIDS, set())
                self.assertNotRegex(text, r"/subscriptions/|AccountKey=|[?&]sig=")
                self.assertNotRegex(text, r"TODO|FIXME|TBD|要記入")

    def test_no_deprecated_runtime(self) -> None:
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
