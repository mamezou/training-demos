"""aws/guardduty-lab の教材を、オフラインで検査する。"""

from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

import check_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws" / "guardduty-lab"
LAB_FILES = ("README.md", "guardduty-lab.yaml", "architecture.drawio", "architecture.svg")
SECRETS = {
    "AWS アカウント ID": re.compile(r"(?<!\d)\d{12}(?!\d)"),
    "AWS アクセスキー": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "秘密鍵": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def read(name: str) -> str:
    return (LAB / name).read_text(encoding="utf-8")


def load_template() -> dict:
    return yaml.load(read("guardduty-lab.yaml"), Loader=check_cleanup_steps.CfnLoader)


class GuardDutyLabTest(unittest.TestCase):
    def test_lab_files_exist(self) -> None:
        for name in LAB_FILES:
            with self.subTest(name=name):
                path = LAB / name
                self.assertTrue(path.is_file())
                self.assertGreater(path.stat().st_size, 0)

    def test_lab_contains_no_binary_files(self) -> None:
        self.assertFalse((LAB / "architecture.png").exists())
        for path in LAB.iterdir():
            if not path.is_file():
                continue
            data = path.read_bytes()
            with self.subTest(path=path.name):
                self.assertNotIn(b"\0", data)
                data.decode("utf-8")

    def test_no_secret_or_account_id(self) -> None:
        for name in LAB_FILES:
            text = read(name)
            for label, pattern in SECRETS.items():
                with self.subTest(name=name, label=label):
                    self.assertIsNone(pattern.search(text))

    def test_template_enables_guardduty_and_required_protection_plans(self) -> None:
        resources = load_template().get("Resources", {})
        detector = resources.get("GuardDutyDetector", {})
        self.assertEqual(detector.get("Type"), "AWS::GuardDuty::Detector")
        properties = detector.get("Properties", {})
        self.assertIn(properties.get("Enable"), (True, "true"))
        self.assertNotIn("DataSources", properties)
        features = {feature.get("Name"): feature.get("Status") for feature in properties.get("Features", [])}
        self.assertEqual(features.get("S3_DATA_EVENTS"), "ENABLED")
        self.assertEqual(features.get("EBS_MALWARE_PROTECTION"), "ENABLED")
        for name in (
            "EKS_AUDIT_LOGS",
            "RDS_LOGIN_EVENTS",
            "LAMBDA_NETWORK_LOGS",
            "RUNTIME_MONITORING",
            "AI_PROTECTION",
        ):
            with self.subTest(feature=name):
                self.assertEqual(features.get(name), "DISABLED")
        self.assertNotIn("EKS_RUNTIME_MONITORING", features)

    def test_template_output_is_detector_id(self) -> None:
        outputs = load_template().get("Outputs", {})
        output = outputs.get("DetectorId", {})
        self.assertEqual(output.get("Value"), {"!Ref": "GuardDutyDetector"})

    def test_readme_has_required_sections_and_commands(self) -> None:
        readme = read("README.md")
        headings = re.findall(r"^## (.+)$", readme, re.M)
        for heading in ("構成", "課金の目安", "前提", "手順", "うまくいかないとき", "削除"):
            with self.subTest(heading=heading):
                self.assertIn(heading, headings)
        for text in (
            "architecture.svg",
            "aws cloudformation deploy",
            "aws guardduty create-sample-findings",
            "Discovery:S3/MaliciousIPCaller",
            "Execution:EC2/MaliciousFile",
            "aws guardduty list-findings",
            "aws guardduty get-findings",
        ):
            with self.subTest(text=text):
                self.assertIn(text, readme)

    def test_deletion_disables_and_verifies_guardduty(self) -> None:
        deletion = read("README.md").split("\n## 削除\n", 1)[1]
        for text in (
            "aws cloudformation delete-stack",
            "aws cloudformation wait stack-delete-complete",
            "aws guardduty list-detectors",
            "aws guardduty update-detector",
            "--no-enable",
            "aws guardduty delete-detector",
        ):
            with self.subTest(text=text):
                self.assertIn(text, deletion)

    def test_deletion_is_self_contained_and_handles_failed_stacks(self) -> None:
        before, deletion = read("README.md").split("\n## 削除\n", 1)
        preparation = deletion.split("aws cloudformation delete-stack", 1)[0]
        for text in (
            "export AWS_REGION=",
            'export AWS_DEFAULT_REGION="$AWS_REGION"',
            "export STACK_NAME=",
        ):
            with self.subTest(text=text):
                self.assertIn(text, preparation)
        after_manual_delete = deletion.split("aws guardduty delete-detector", 1)[1]
        self.assertIn("DELETE_FAILED", after_manual_delete)
        self.assertIn("aws cloudformation delete-stack", after_manual_delete)
        troubleshooting = before.split("\n## うまくいかないとき\n", 1)[1]
        self.assertIn("ROLLBACK_COMPLETE", troubleshooting)
        self.assertIn("aws cloudformation delete-stack", troubleshooting)

    def test_bash_blocks_are_syntactically_valid(self) -> None:
        blocks = re.findall(r"```bash\n(.*?)```", read("README.md"), re.S)
        self.assertGreaterEqual(len(blocks), 10)
        for number, block in enumerate(blocks, 1):
            with self.subTest(block=number):
                with tempfile.NamedTemporaryFile("w", suffix=".sh") as script:
                    script.write(block)
                    script.flush()
                    result = subprocess.run(["bash", "-n", script.name], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_relative_links_exist(self) -> None:
        readme = read("README.md")
        links = re.findall(r"\]\(([^)\s]+)\)", readme)
        self.assertTrue(links)
        for link in links:
            if link.startswith(("https://", "#")):
                continue
            target = link.split("#", 1)[0]
            with self.subTest(link=link):
                self.assertTrue((LAB / target).exists())

    def test_svg_diagram_is_text_without_embedded_binary_or_script(self) -> None:
        data = (LAB / "architecture.svg").read_bytes()
        self.assertNotIn(b"\0", data)
        text = data.decode("utf-8")
        self.assertTrue(text.lstrip().startswith("<?xml"))
        self.assertEqual(ET.fromstring(text).tag, "{http://www.w3.org/2000/svg}svg")
        for text_fragment in ("<script", "base64", "data:"):
            with self.subTest(text_fragment=text_fragment):
                self.assertNotIn(text_fragment, text)

    def test_diagram_edges_are_connected(self) -> None:
        cells = list(ET.fromstring(read("architecture.drawio")).iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        edges = [cell for cell in cells if cell.get("edge") == "1"]
        self.assertTrue(edges)
        for edge in edges:
            with self.subTest(edge=edge.get("id")):
                self.assertIn(edge.get("source"), ids)
                self.assertIn(edge.get("target"), ids)

    def test_catalog_has_entry(self) -> None:
        catalog = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        rows = [line for line in catalog.splitlines()
                if line.startswith("|") and "(aws/guardduty-lab/)" in line]
        self.assertEqual(len(rows), 1)
        self.assertIn("削除", rows[0])
        for link in re.findall(r"\]\(([^)\s]+)\)", rows[0]):
            with self.subTest(link=link):
                self.assertTrue((REPO_ROOT / link).exists())

    def test_no_deprecated_runtime(self) -> None:
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
