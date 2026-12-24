"""azure/az104/private-endpoint-storage-bicep の教材の整合性テスト。

check_cleanup_steps.py は CloudFormation だけを対象とするので、Bicep の教材の削除手順はここで確かめる。
Azure には接続しない。Bicep の構文は `az bicep build` で別に確かめる。
"""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import check_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "azure/az104/private-endpoint-storage-bicep"
LAB_LINK = "azure/az104/private-endpoint-storage-bicep/"

GUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
# 組み込みロール Storage Blob Data Contributor。全テナント共通の公開値
PUBLIC_GUIDS = {"ba92f5b4-2d11-453d-a403-e96b0029c9fe"}


def read(path):
    return path.read_text(encoding="utf-8")


class PrivateEndpointLabTest(unittest.TestCase):
    def test_no_account_information(self):
        for path in sorted(LAB.iterdir()):
            if path.name.startswith("lab_ssh_key"):  # 手順で作る鍵。Git の管理外
                continue
            with self.subTest(path.name):
                text = read(path)
                self.assertEqual(set(GUID.findall(text)) - PUBLIC_GUIDS, set())
                self.assertNotRegex(text, r"/subscriptions/|PRIVATE KEY|AccountKey=")

    def test_cleanup_deletes_the_group_created_in_the_steps(self):
        readme = read(LAB / "README.md")
        section = check_cleanup_steps.cleanup_section(readme)
        created = re.search(r"^RG=(\S+)\naz group create -n \"\$RG\"", readme, re.M)
        self.assertIsNotNone(created)
        self.assertIn(f"RG={created[1]}\n", section)
        self.assertIn('az group delete -n "$RG" --yes', section)
        self.assertIn('az group exists -n "$RG"', section)
        self.assertIn('az resource list -g "$RG" --query "[].{name:name, type:type}" -o table', section)
        self.assertIn('az group exists -n NetworkWatcherRG', section)
        self.assertIn('機械的に削除せず', section)

    def test_default_vm_size_is_current_generation(self):
        self.assertIn("param vmSize string = 'Standard_B2ats_v2'", read(LAB / "main.bicep"))

    def test_rbac_comment_matches_actual_permission(self):
        bicep = read(LAB / "main.bicep")
        self.assertIn("Blob の読み書き・削除を行う組み込みロール", bicep)
        self.assertIn("Storage Blob Data Contributor", bicep)
        self.assertIn("Storage Account スコープに限定", bicep)

    def test_outputs_used_in_readme_exist(self):
        used = set(re.findall(r"\$\(output (\w+)\)", read(LAB / "README.md")))
        defined = set(re.findall(r"^output (\w+) ", read(LAB / "main.bicep"), re.M))
        self.assertTrue(used)
        self.assertLessEqual(used, defined)

    def test_relative_links(self):
        for readme in (LAB / "README.md", LAB.parent / "README.md", REPO_ROOT / "README.md"):
            for link in re.findall(r"\]\(([^)#\s]+)", read(readme)):
                if "://" not in link:
                    with self.subTest(readme=str(readme), link=link):
                        self.assertTrue((readme.parent / link).exists())

    def test_catalog_entry(self):
        rows = [row for row in read(REPO_ROOT / "README.md").splitlines()
                if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**要削除**", rows[0])

    def test_diagram_edges_refer_to_existing_cells(self):
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            for key in ("parent", "source", "target"):
                if cell.get(key) is not None:
                    self.assertIn(cell.get(key), ids)

    def test_no_deprecated_runtime(self):
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
