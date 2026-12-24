#!/usr/bin/env python3
"""github/gh300/oidc-aws-deploy の教材を、オフラインで検査する。

標準ライブラリだけで動き、AWS にも GitHub にも接続しない。
Terraform の構文は対象外なので、terraform fmt と terraform validate で別に検査する。

使い方:
    python3 scripts/check_oidc_aws_deploy.py
"""

from __future__ import annotations

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
COURSE = REPO_ROOT / "github" / "gh300"
LAB = COURSE / "oidc-aws-deploy"
LAB_FILES = (
    "README.md", "architecture.drawio", "main.tf", "outputs.tf", "sample-repo/deploy.yml",
    "sample-repo/site/index.html", "terraform.tfvars.example", "variables.tf", "versions.tf",
)
SECRETS = {
    "AWS アカウント ID": re.compile(r"(?<!\d)\d{12}(?!\d)"),
    "AWS アクセスキー": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub トークン": re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}"),
    "秘密鍵": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def read(name: str) -> str:
    return (LAB / name).read_text(encoding="utf-8")


class OidcAwsDeployTest(unittest.TestCase):
    def test_no_secret_or_account_id(self) -> None:
        # 受講者の手元にできる tfvars や tfstate は見ず、配布するファイルだけを検査する
        for path in [COURSE / "README.md", *(LAB / name for name in LAB_FILES)]:
            text = path.read_text(encoding="utf-8")
            for label, pattern in SECRETS.items():
                with self.subTest(path=path.name, label=label):
                    self.assertIsNone(pattern.search(text))

    def test_relative_links_exist(self) -> None:
        for readme in (COURSE / "README.md", LAB / "README.md"):
            links = re.findall(r"\]\(([^)\s]+)\)", readme.read_text(encoding="utf-8"))
            self.assertTrue(links)
            for link in links:
                if link.startswith(("https://", "#")):
                    continue
                with self.subTest(readme=readme.parent.name, link=link):
                    self.assertTrue((readme.parent / link).exists())

    def test_readme_has_required_sections(self) -> None:
        headings = re.findall(r"^## (.+)$", read("README.md"), re.M)
        for heading in ("構成", "課金の目安", "前提", "手順", "うまくいかないとき", "削除"):
            with self.subTest(heading=heading):
                self.assertIn(heading, headings)
        deletion = read("README.md").split("\n## 削除\n")[1]
        self.assertIn("terraform destroy", deletion)
        self.assertIn("gh repo delete", deletion)
        self.assertIn("aws iam list-open-id-connect-providers", deletion)

    def test_provider_version_is_constrained(self) -> None:
        # ほかの Terraform のハンズオンと同じく、ロックファイルは terraform init で作らせ、Git では管理しない
        self.assertIn('version = "~> 6.0"', read("versions.tf"))
        ignored = (COURSE / ".gitignore").read_text(encoding="utf-8").splitlines()
        for name in (".terraform.lock.hcl", "*.tfstate", "*.tfstate.*", "*.tfvars", "**/.terraform/*"):
            with self.subTest(name=name):
                self.assertIn(name, ignored)

    def test_github_owner_validation(self) -> None:
        block = read("variables.tf").split('variable "github_owner" {')[1].split("\nvariable ")[0]
        match = re.search(r'regex\("([^"]+)"', block)
        self.assertIsNotNone(match)
        for owner, valid in (("octo-org", True), ("Octo1", True), ("octo_org", False),
                             ("-octo", False), ("octo/repo", False), ("*", False)):
            with self.subTest(owner=owner):
                self.assertEqual(re.search(match.group(1), owner) is not None, valid)

    def test_readme_commands_name_their_target(self) -> None:
        blocks = "\n".join(re.findall(r"```bash\n(.*?)```", read("README.md"), re.S))
        watches = re.findall(r"^gh run watch.*$", blocks, re.M)
        self.assertEqual(watches, ['gh run watch "$RUN_ID"', 'gh run watch "$DENY_RUN_ID"'])
        self.assertEqual(re.findall(r"^rm .*$", blocks, re.M), [
            "rm -rf -- .terraform .terraform.lock.hcl terraform.tfstate terraform.tfstate.* terraform.tfvars",
            'rm -rf -- "${WORK_DIR:?}"',
        ])
        # 手元の Terraform のファイルは、LAB_DIR に移ってから消す
        self.assertIn('cd "${LAB_DIR:?}"\nrm -rf -- .terraform ', blocks)
        # 一致しないと終了コードが1になる grep で、有無を判定しない
        self.assertNotIn("| grep", blocks)

    def test_trust_policy_is_exact_match(self) -> None:
        trust = read("main.tf").split('"trust" {')[1].split("\nresource ")[0]
        self.assertEqual(re.findall(r'test\s*=\s*"(\w+)"', trust), ["StringEquals"] * 2)
        for claim in ("aud", "sub"):
            self.assertIn(f"token.actions.githubusercontent.com:{claim}", trust)

    def test_workflow_uses_oidc_and_pinned_actions(self) -> None:
        workflow = read("sample-repo/deploy.yml")
        self.assertRegex(workflow, r"(?m)^  id-token: write\b")
        self.assertNotRegex(workflow, r"(?i)aws-access-key-id|aws-secret-access-key|secrets\.")
        actions = re.findall(r"uses: (\S+)", workflow)
        self.assertEqual(len(actions), 2)
        for action in actions:
            with self.subTest(action=action):
                self.assertRegex(action, r"@[0-9a-f]{40}$")

    def test_workflow_variables_are_set_in_readme(self) -> None:
        used = set(re.findall(r"vars\.(\w+)", read("sample-repo/deploy.yml")))
        registered = set(re.findall(r"gh variable set (\w+)", read("README.md")))
        self.assertEqual(used, registered)

    def test_outputs_used_in_readme_exist(self) -> None:
        used = set(re.findall(r"output -raw (\w+)", read("README.md")))
        defined = set(re.findall(r'^output "(\w+)"', read("outputs.tf"), re.M))
        self.assertTrue(used)
        self.assertLessEqual(used, defined)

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
                if line.startswith("|") and "(github/gh300/oidc-aws-deploy/)" in line]
        self.assertEqual(len(rows), 1)
        self.assertIn("削除", rows[0])

    def test_no_deprecated_runtime(self) -> None:
        findings, count = check_deprecated_runtimes.scan([COURSE])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
