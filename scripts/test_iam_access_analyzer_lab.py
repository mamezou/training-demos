"""aws/iam-access-analyzer-lab の教材の整合性テスト。

AWS には接続しない。テンプレートの構文と参照、手順書との対応、削除手順を確かめる。
"""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import check_cleanup_steps
import check_deprecated_runtimes
from check_oidc_aws_deploy import SECRETS

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws/iam-access-analyzer-lab"
LAB_LINK = "aws/iam-access-analyzer-lab/"
LAB_FILES = ("README.md", "architecture.drawio", "template.yaml")


def read(path):
    return path.read_text(encoding="utf-8")


def walk(value):
    """入れ子の中の (キー, 値) をすべて返す。"""
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


class IamAccessAnalyzerLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(LAB / "README.md")
        cls.cleanup = check_cleanup_steps.cleanup_section(cls.readme)
        (cls.template,) = check_cleanup_steps.load_documents(LAB / "template.yaml")
        cls.resources = cls.template["Resources"]

    def test_no_secret_or_account_id(self):
        for name in LAB_FILES:
            for label, pattern in SECRETS.items():
                with self.subTest(name=name, label=label):
                    self.assertIsNone(pattern.search(read(LAB / name)))

    def test_template_references_are_defined(self):
        names = set(self.resources) | set(self.template["Parameters"])
        conditions = set(self.template["Conditions"])
        for key, value in walk(self.template):
            if key == "!Ref":
                used, defined = {value}, names
            elif key == "!GetAtt":
                used, defined = {value.split(".")[0]}, names
            elif key == "!Sub":
                used = {name.split(".")[0] for name in re.findall(r"\$\{([^}]+)\}", value)}
                defined = names
            elif key == "!If":
                used, defined = {value[0]}, conditions
            elif key == "Condition" and isinstance(value, str):
                used, defined = {value}, conditions
            else:
                continue
            used = {name for name in used if not name.startswith("AWS::")}
            with self.subTest(key=key, value=value):
                self.assertLessEqual(used, defined)

    def test_paid_analyzer_is_opt_in(self):
        self.assertEqual(self.template["Parameters"]["CreateUnusedAccessAnalyzer"]["Default"], "false")
        types = {resource["Properties"]["Type"]: resource["Condition"]
                 for resource in self.resources.values()
                 if resource["Type"] == "AWS::AccessAnalyzer::Analyzer"}
        self.assertEqual(types, {"ACCOUNT": "HasExternalAnalyzer",
                                 "ACCOUNT_UNUSED_ACCESS": "HasUnusedAccessAnalyzer"})

    def test_paid_step_warns_and_checks_all_regions_before_creation(self):
        step = self.readme.split("### 8. ", 1)[1].split("\n## ", 1)[0]
        order = [step.index(text) for text in (
            "日割り計算はありません",
            "aws ec2 describe-regions",
            '--region "$REGION" --type ACCOUNT_UNUSED_ACCESS',
            "CreateUnusedAccessAnalyzer=true",
        )]
        self.assertEqual(order, sorted(order))

    def test_external_share_is_limited_to_documentation_range(self):
        policy = self.resources["SharedBucketPolicy"]
        self.assertEqual(policy["Condition"], "IsShared")
        (statement,) = policy["Properties"]["PolicyDocument"]["Statement"]
        self.assertEqual(statement["Action"], "s3:GetObject")
        self.assertEqual(statement["Condition"], {"IpAddress": {"aws:SourceIp": "203.0.113.0/24"}})
        block = self.resources["SharedBucket"]["Properties"]["PublicAccessBlockConfiguration"]
        self.assertEqual(set(block.values()), {"true"})
        self.assertEqual(len(block), 4)

    def test_fixed_policy_has_no_wildcard_resource(self):
        (policy,) = self.resources["AppRole"]["Properties"]["Policies"]
        self.assertIn(f"--policy-name {policy['PolicyName']} ", self.readme)
        condition, broad, least = policy["PolicyDocument"]["Statement"]["!If"]
        self.assertEqual(condition, "IsBroad")
        self.assertEqual([s["Action"] for s in broad], ["s3:*", "iam:PassRole"])
        self.assertEqual([s["Action"] for s in least], ["s3:ListBucket", "s3:GetObject"])
        self.assertNotIn("*", [s["Resource"] for s in least])

    def test_parameter_overrides_in_readme_are_valid(self):
        parameters = self.template["Parameters"]
        overrides = re.findall(r"--parameter-overrides (\w+)=(\S+)", self.readme)
        self.assertEqual({name for name, _ in overrides}, set(parameters))
        for name, value in overrides:
            if not value.startswith('"$'):
                with self.subTest(name=name):
                    self.assertIn(value, parameters[name]["AllowedValues"])

    def test_outputs_used_in_readme_exist(self):
        used = set(re.findall(r"\$\(output (\w+)\)", self.readme))
        self.assertTrue(used)
        self.assertLessEqual(used, set(self.template["Outputs"]))

    def test_readme_covers_required_steps(self):
        headings = re.findall(r"^#{2,3} (.+)$", self.readme, re.M)
        for heading in ("課金の目安", "前提", "手順", "うまくいかないとき", "削除"):
            with self.subTest(heading=heading):
                self.assertIn(heading, headings)
        for command in ("start-resource-scan", "list-findings-v2", "validate-policy",
                        "simulate-principal-policy", "get-access-key-last-used", "--status Inactive"):
            with self.subTest(command=command):
                self.assertIn(command, self.readme)

    def test_cleanup_removes_what_blocks_stack_deletion(self):
        # スタックの外で作るもの(ファイル、アクセスキー)は、スタックより先に消す
        order = [self.cleanup.index(command) for command in (
            'aws s3 rm "s3://${BUCKET:?}" --recursive',
            "aws iam delete-access-key",
            'aws cloudformation delete-stack --stack-name "$STACK"',
            "aws cloudformation wait stack-delete-complete",
            "aws s3api head-bucket",
            "aws accessanalyzer list-analyzers",
            "aws iam delete-service-linked-role",
        )]
        self.assertEqual(order, sorted(order))
        for logical_id in re.findall(r"--logical-resource-id (\w+)", self.cleanup):
            with self.subTest(logical_id=logical_id):
                self.assertIn(logical_id, self.resources)

    def test_cleanup_uses_the_stack_created_in_the_steps(self):
        for name in ("AWS_REGION", "STACK"):
            with self.subTest(name=name):
                values = re.findall(rf"^export {name}=(\S+)$", self.readme, re.M)
                self.assertEqual(len(values), 2)
                self.assertEqual(len(set(values)), 1)

    def test_relative_links(self):
        for readme in (LAB / "README.md", REPO_ROOT / "README.md"):
            for link in re.findall(r"\]\(([^)#\s]+)", read(readme)):
                if "://" not in link:
                    with self.subTest(readme=str(readme), link=link):
                        self.assertTrue((readme.parent / link).exists())

    def test_catalog_entry(self):
        rows = [row for row in read(REPO_ROOT / "README.md").splitlines()
                if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**要削除**", rows[0])

    def test_diagram_edges_are_connected(self):
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        edges = [cell for cell in cells if cell.get("edge") == "1"]
        self.assertTrue(edges)
        for edge in edges:
            with self.subTest(edge=edge.get("id")):
                self.assertIn(edge.get("source"), ids)
                self.assertIn(edge.get("target"), ids)

    def test_no_deprecated_runtime(self):
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
