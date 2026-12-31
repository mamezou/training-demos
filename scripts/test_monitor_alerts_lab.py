"""azure/az104/monitor-alerts-lab の教材の整合性テスト。

PyYAMLを使ってファイルを検査し、Azure には接続しない。
Bicep の構文は `az bicep build --file main.bicep --stdout` で別に確かめる。
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

import check_azure_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "azure" / "az104" / "monitor-alerts-lab"
LAB_LINK = "azure/az104/monitor-alerts-lab/"
EXPECTED_FILES = {
    "README.md",
    "main.bicep",
    "main.parameters.example.json",
    "cloud-init.yaml",
    "architecture.drawio",
}
RESOURCE_TYPES = {
    "Microsoft.Compute/virtualMachines/extensions",
    "Microsoft.Insights/actionGroups",
    "Microsoft.Insights/dataCollectionRuleAssociations",
    "Microsoft.Insights/dataCollectionRules",
    "Microsoft.Insights/metricAlerts",
    "Microsoft.Insights/scheduledQueryRules",
    "Microsoft.OperationalInsights/workspaces",
}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n", text, re.M)
    if not match:
        raise AssertionError(f"見出しがありません: {heading}")
    following = re.search(r"^## ", text[match.end():], re.M)
    end = match.end() + following.start() if following else len(text)
    return text[match.start():end]


class MonitorAlertsLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme_path = LAB / "README.md"
        cls.bicep_path = LAB / "main.bicep"
        cls.readme = read(cls.readme_path)
        cls.bicep = read(cls.bicep_path)

    def test_expected_file_set_is_complete_and_small(self) -> None:
        files = {path.name for path in LAB.iterdir() if path.is_file()}
        self.assertLessEqual(len(files), 8)
        self.assertLessEqual(EXPECTED_FILES, files)

    def test_bicep_deploys_monitoring_pipeline_and_alerts(self) -> None:
        types = set(re.findall(r"^resource \w+ '([^'@]+)@", self.bicep, re.M))
        self.assertLessEqual(RESOURCE_TYPES, types)
        self.assertIn("type: 'AzureMonitorLinuxAgent'", self.bicep)
        self.assertIn("dataCollectionRuleId: dcr.id", self.bicep)
        self.assertIn("actionGroupId: actionGroup.id", self.bicep)
        self.assertIn("metricName: 'Percentage CPU'", self.bicep)
        self.assertIn("timeAggregation: 'Count'", self.bicep)
        self.assertIsNone(re.search(r"@\d{4}-\d{2}-\d{2}-preview", self.bicep))

    def test_parameters_match_readme_and_example(self) -> None:
        params = re.findall(r"^param (\w+) \w+( =)?", self.bicep, re.M)
        required = {name for name, has_default in params if not has_default}
        example = json.loads(read(LAB / "main.parameters.example.json"))["parameters"]
        self.assertEqual(set(example), required)
        for name, _ in params:
            with self.subTest(parameter=name):
                self.assertIn(f"`{name}`", self.readme)
        for name in required:
            with self.subTest(required_parameter=name):
                self.assertGreaterEqual(len(re.findall(rf"\b{name}=\"", self.readme)), 2)

    def test_outputs_used_in_readme_exist(self) -> None:
        used = set(re.findall(r"\$\(out (\w+)\)", self.readme))
        defined = set(re.findall(r"^output (\w+) ", self.bicep, re.M))
        self.assertTrue(used)
        self.assertLessEqual(used, defined)

    def test_cloud_init_shell_scripts_are_valid(self) -> None:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not installed")
        document = yaml.safe_load(read(LAB / "cloud-init.yaml"))
        files = {item["path"]: item["content"] for item in document["write_files"]}
        self.assertEqual(
            set(files), {"/usr/local/sbin/lab-cpu-load", "/usr/local/sbin/lab-log-test"})
        for path, script in files.items():
            with self.subTest(path=path):
                self.assertTrue(script.startswith("#!/bin/bash\n"))
                result = subprocess.run(
                    [bash, "-n"], input=script, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_exercise_marker_and_run_commands_are_consistent(self) -> None:
        cloud_init = read(LAB / "cloud-init.yaml")
        for text in (self.bicep, self.readme, cloud_init):
            with self.subTest(text=text[:20]):
                self.assertIn("AZ104_LOG_ALERT_TEST", text)
        self.assertIn("lab-cpu-load", cloud_init)
        self.assertIn("lab-cpu-load", self.readme)
        self.assertIn("az vm run-command invoke", self.readme)
        self.assertIn("SSHではログインしません", self.readme)

    def test_readme_covers_operations_cost_troubleshooting_and_cleanup(self) -> None:
        positions = [
            self.readme.index(heading) for heading in (
                "## 構成図", "## 前提条件", "## 構築手順", "## アラート発報の確認",
                "## トラブルシュート", "## 削除")
        ]
        self.assertEqual(positions, sorted(positions))
        for phrase in (
            "Azure Monitor エージェント", "データ収集ルール", "メトリックアラート", "ログアラート",
            "アクショングループ", "課金の目安", "発生", "解決済み", "メール",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.readme)
        trouble = section(self.readme, "トラブルシュート")
        self.assertGreaterEqual(len(re.findall(r"^### ", trouble, re.M)), 5)
        cleanup = section(self.readme, "削除")
        self.assertIn(
            'az monitor log-analytics workspace delete -g "$RG" -n "$WORKSPACE" --force --yes',
            cleanup)
        self.assertIn('az group delete -n "$RG" --yes', cleanup)
        self.assertIn('az group exists -n "$RG"', cleanup)
        self.assertGreaterEqual(len(re.findall(r"```kusto\n", self.readme)), 2)

    def test_cleanup_checker_accepts_bicep_cleanup_steps(self) -> None:
        problems = check_azure_cleanup_steps.find_problems(
            check_azure_cleanup_steps.Lab(self.bicep_path, "Bicep", False), self.readme)
        self.assertEqual(problems, [])

    def test_shell_variables_are_defined(self) -> None:
        code = "\n".join(re.findall(r"```bash\n(.*?)```", self.readme, re.S))
        used = set(re.findall(r"\$\{?([A-Z][A-Z_]+)", code))
        defined = set(re.findall(r"(?:^|[\s(;])([A-Z][A-Z_]+)=", code, re.M))
        defined |= set(re.findall(r"\bread -rp \"[^\"]*\" ([A-Z_]+)", code))
        self.assertEqual(used - defined, set())

    def test_bash_blocks_are_valid_syntax(self) -> None:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not installed")
        blocks = re.findall(r"```bash\n(.*?)```", self.readme, re.S)
        self.assertGreaterEqual(len(blocks), 8)
        for index, block in enumerate(blocks, 1):
            with self.subTest(block=index):
                result = subprocess.run(
                    [bash, "-n"], input=block, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_drawio_is_valid_and_covers_the_flow(self) -> None:
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            if cell.get("edge") == "1":
                with self.subTest(edge=cell.get("id")):
                    self.assertIn(cell.get("source"), ids)
                    self.assertIn(cell.get("target"), ids)
        diagram = "\n".join(html.unescape(cell.get("value", "")) for cell in cells)
        for label in (
            "vm-<prefix>", "dcr-<prefix>", "log-<prefix>", "alert-<prefix>-cpu-high",
            "alert-<prefix>-test-log", "ag-<prefix>", "受講者", "メール",
        ):
            with self.subTest(label=label):
                self.assertIn(label, diagram)

        raw_labels = [cell.get("value", "") for cell in cells if "prefix" in cell.get("value", "")]
        self.assertTrue(raw_labels)
        for label in raw_labels:
            with self.subTest(raw_label=label):
                self.assertNotIn("<prefix>", label)
                self.assertIn("&lt;prefix&gt;", label)

        self.assertFalse((LAB / "architecture.png").exists())

    def test_catalog_and_course_index_link_to_lab(self) -> None:
        top = read(REPO_ROOT / "README.md")
        rows = [row for row in top.splitlines() if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**要削除**", rows[0])
        self.assertIn("[monitor-alerts-lab](monitor-alerts-lab/)", read(LAB.parent / "README.md"))

    def test_relative_links_in_lab_readme_exist(self) -> None:
        links = re.findall(r"\]\(([^)\s]+)\)", self.readme)
        self.assertTrue(links)
        for link in links:
            if link.startswith(("https://", "#")):
                continue
            target = link.split("#", 1)[0]
            with self.subTest(link=link):
                self.assertTrue((LAB / target).exists())

    def test_no_secrets_account_ids_or_unfinished_text(self) -> None:
        patterns = {
            "GUID": r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b",
            "メールアドレス": r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}",
            "秘密鍵": r"BEGIN [A-Z ]*PRIVATE KEY",
            "公開鍵": r"ssh-(?:rsa|ed25519) AAAA",
            "アクセスキー": r"(?i)(accountkey|accesskey|clientsecret)\s*=",
            "未記入": r"TODO|FIXME|TBD|要記入",
        }
        for path in sorted(LAB.iterdir()):
            if not path.is_file() or path.suffix == ".png":
                continue
            text = read(path)
            for label, pattern in patterns.items():
                with self.subTest(file=path.name, kind=label):
                    self.assertIsNone(re.search(pattern, text))
            self.assertNotIn("/subscriptions/", text)

    def test_no_deprecated_runtime(self) -> None:
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
