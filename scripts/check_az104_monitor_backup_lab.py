#!/usr/bin/env python3
"""azure/az104/monitor-backup-bicep の手順書、Bicep テンプレート、構成図の整合を検査する。

標準ライブラリだけで動き、Azure にも外部にも接続しない。
Bicep の構文は検査しない。構文は `az bicep build --file main.bicep --stdout` で確かめる。

使い方:
    python3 scripts/check_az104_monitor_backup_lab.py
"""

from __future__ import annotations

import html
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent / "azure" / "az104" / "monitor-backup-bicep"
FILES = ("README.md", "main.bicep", "cloud-init.yaml", "architecture.drawio")


def read(name: str) -> str:
    return (LAB / name).read_text(encoding="utf-8")


def between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


class MonitorBackupLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = read("README.md")
        cls.bicep = read("main.bicep")
        cls.cells = list(ET.fromstring(read("architecture.drawio")).iter("mxCell"))
        cls.diagram = "\n".join(html.unescape(cell.get("value", "")) for cell in cls.cells)

    def test_parameters_match(self) -> None:
        params = re.findall(r"^param (\w+) \w+( =)?", self.bicep, re.M)
        table = between(self.readme, "変えられるパラメーター", "**期待結果**")
        self.assertEqual({name for name, _ in params},
                         set(re.findall(r"^\| `(\w+)` \|", table, re.M)))
        # 既定値のないパラメーターは、what-if と create の両方で渡す
        for name in (name for name, default in params if not default):
            with self.subTest(name=name):
                self.assertEqual(len(re.findall(rf"\b{name}=\"", self.readme)), 2)

    def test_outputs_match(self) -> None:
        outputs = re.findall(r"^output (\w+) ", self.bicep, re.M)
        self.assertEqual(set(outputs), set(re.findall(r"\$\(out (\w+)\)", self.readme)))

    def test_resource_names_match(self) -> None:
        names = re.findall(r"^\s*name: '([a-z]+-\$\{prefix\}[a-z-]*)'", self.bicep, re.M)
        names = [name.replace("${prefix}", "<prefix>") for name in names]
        self.assertGreaterEqual(len(names), 13)
        for name in names + ["snet-vm", "policy-vm-daily", "Allow-SSH-From-Lab"]:
            with self.subTest(name=name):
                self.assertIn(f"`{name}`", self.readme)
                # DCR の関連付けは、図では矢印で表している
                if not name.startswith("dcra-"):
                    self.assertIn(name, self.diagram)
        for name in ("snet-vm", "policy-vm-daily", "Allow-SSH-From-Lab"):
            self.assertIn(f"'{name}'", self.bicep)

    def test_diagram_prefix_is_visible(self) -> None:
        # html=1 のラベルは HTML として描かれる。属性値を読んだ時点で &lt;prefix&gt; なら
        # 図に <prefix> と出る。生の <prefix> だとタグとして扱われ、図から消える
        labels = [cell.get("value", "") for cell in self.cells if "prefix" in cell.get("value", "")]
        self.assertTrue(labels)
        for label in labels:
            with self.subTest(label=label):
                self.assertNotIn("<prefix>", label)
                self.assertNotIn("&amp;", label)
                self.assertEqual(label.count("prefix"), label.count("&lt;prefix&gt;"))

    def test_shell_variables_are_defined(self) -> None:
        code = "\n".join(re.findall(r"```bash\n(.*?)```", self.readme, re.S))
        used = set(re.findall(r"\$\{?([A-Z][A-Z_]+)", code))
        defined = set(re.findall(r"(?:^|[\s(;'])([A-Z][A-Z_]+)=", code, re.M))
        defined |= set(re.findall(r'\bread -rp "[^"]*" ([A-Z_]+)', code))
        self.assertEqual(used - defined, set())

    def test_recovery_point_is_selected_for_each_restore(self) -> None:
        for start, end, restore in (
            ("#### 8-2.", "#### 8-3.", "az backup restore files mount-rp"),
            ("#### 9-2.", "#### 9-3.", "az backup restore restore-disks"),
        ):
            with self.subTest(step=start):
                step = between(self.readme, start, end)
                self.assertLess(step.index("RP=$(pick_rp)"), step.index(restore))
        # 選ぶ基準になる時刻は、データを消す前に記録する
        step = between(self.readme, "#### 8-1.", "#### 8-2.")
        self.assertLess(step.index("DELETED_AT=$("), step.index("sudo rm "))

    def test_vm_deletion_only_targets_existing_vms(self) -> None:
        section = between(self.readme, "### 削除2.", "### 削除3.")
        self.assertLess(section.index("az vm list"), section.index("az vm delete"))
        self.assertNotIn('az vm delete -g "$RG" -n "$RESTORED_VM"', section)

    def test_diagram_edges_are_connected(self) -> None:
        ids = [cell.get("id") for cell in self.cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in self.cells:
            if cell.get("edge") == "1":
                with self.subTest(edge=cell.get("id")):
                    self.assertIn(cell.get("source"), ids)
                    self.assertIn(cell.get("target"), ids)

    def test_vm_files_used_in_readme_are_created(self) -> None:
        cloud_init = read("cloud-init.yaml")
        self.assertIn("loadFileAsBase64('cloud-init.yaml')", self.bicep)
        for path in ("/srv/lab-data/orders.csv", "/usr/local/sbin/lab-cpu-load"):
            self.assertIn(path, self.readme)
            self.assertIn(f"path: {path}", cloud_init)
        # ログアラートが探す文字列を、VM のスクリプトが書き込んでいる
        self.assertIn("LAB_DATA_MISSING", self.bicep)
        self.assertIn("LAB_DATA_MISSING", cloud_init)

    def test_restore_point_collection_cleanup_is_selective(self) -> None:
        section = between(self.readme, "### 削除3.", "### 削除4.")
        self.assertIn("Microsoft.Compute/restorePointCollections", section)
        self.assertIn("starts_with(name, 'AzureBackup_${VM}_')", section)
        self.assertIn('az resource delete --ids "$id"', section)
        # 同名のVMがほかにもあり得るので、作成元のVMを確かめてから消す
        self.assertLess(section.index("sourceVm:source.id"),
                        section.index('az resource delete --ids "$id"'))
        self.assertNotIn("az group delete", section)
        self.assertIn("リソースグループ自体は削除しない", section)

    def test_soft_deleted_vault_troubleshooting_is_current(self) -> None:
        section = between(self.readme, "### 8. 作り直しのデプロイ", "\n## 理解度確認問題")
        self.assertIn("同名のコンテナーを作成できます", section)
        self.assertIn("必ず失敗するわけではありません", section)
        self.assertIn("prefix=az104mon2", section)
        self.assertNotIn("残っていれば、手順3", section)

    def test_deletion_order(self) -> None:
        section = self.readme[self.readme.index("\n## 削除\n"):]
        positions = [section.index(command) for command in (
            "az backup protection disable", "az backup item list", "az backup vault delete",
            "az group delete", "az group exists")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("--delete-backup-data true", section)

    def test_exercises_and_troubleshooting(self) -> None:
        kql = between(self.readme, "\n## KQL演習\n", "\n## トラブルシュート\n")
        exercises = kql.split("\n### 演習")[1:]
        self.assertGreaterEqual(len(exercises), 3)
        for exercise in exercises:
            self.assertIn("解答例", exercise)
            self.assertIn("```kusto", exercise)
        trouble = between(self.readme, "\n## トラブルシュート\n", "\n## 理解度確認問題\n")
        self.assertGreaterEqual(trouble.count("\n### "), 5)

    def test_quiz_explains_every_option(self) -> None:
        quiz = between(self.readme, "\n## 理解度確認問題\n", "\n## 削除\n")
        questions = quiz.split("\n### 問")[1:]
        self.assertGreaterEqual(len(questions), 8)
        for question in questions:
            with self.subTest(question=question.split("\n", 1)[0]):
                body, answer = question.split("<details>")
                options = set(re.findall(r"^- ([A-D])\. ", body, re.M))
                correct = set(re.search(r"\*\*正解: ([A-D、]+)\*\*", answer)[1].split("、"))
                self.assertEqual(len(options), 4)
                self.assertEqual(set(re.findall(r"^- ([A-D]): ", answer, re.M)), correct)
                self.assertEqual(set(re.findall(r"^- ([A-D])\(誤り\): ", answer, re.M)),
                                 options - correct)

    def test_no_secrets_or_unfinished_text(self) -> None:
        patterns = {
            "GUID": r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b",
            "メールアドレス": r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}",
            "秘密鍵": r"BEGIN [A-Z ]*PRIVATE KEY",
            "公開鍵": r"ssh-(?:rsa|ed25519) AAAA",
            "パスワード": r"adminPassword",
            "未記入": r"TODO|FIXME|TBD|要記入",
        }
        for name in FILES:
            for label, pattern in patterns.items():
                with self.subTest(file=name, kind=label):
                    self.assertIsNone(re.search(pattern, read(name)))


if __name__ == "__main__":
    unittest.main()
