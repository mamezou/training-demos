#!/usr/bin/env python3
"""azure/az900/policy-governance-bicep の手順書、Bicep テンプレート、構成図の整合を検査する。

標準ライブラリによる検査は Azure にも外部にも接続しない。Azure CLI と Bicep CLI が
既にインストール済みの環境では、`az bicep build --file main.bicep --stdout` による
構文確認も行う。Bicep CLI が無い環境では、そのテストだけをスキップする。

使い方:
    python3 scripts/check_az900_policy_governance_lab.py
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "azure" / "az900" / "policy-governance-bicep"
FILES = ("README.md", "main.bicep", "governance.bicep", "architecture.drawio")


def read(name: str) -> str:
    return (LAB / name).read_text(encoding="utf-8")


def between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def resource_block(text: str, declaration: str) -> str:
    begin = text.index(declaration)
    match = re.search(r"\nresource |\nmodule |\noutput ", text[begin + len(declaration):])
    if match is None:
        return text[begin:]
    end = begin + len(declaration) + match.start()
    return text[begin:end]


class PolicyGovernanceLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = read("README.md")
        cls.main = read("main.bicep")
        cls.governance = read("governance.bicep")
        cls.cells = list(ET.fromstring(read("architecture.drawio")).iter("mxCell"))
        cls.diagram = "\n".join(html.unescape(cell.get("value", "")) for cell in cls.cells)
        cls.top_readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        cls.az900_readme = (REPO_ROOT / "azure" / "az900" / "README.md").read_text(encoding="utf-8")

    def test_bicep_is_subscription_scoped_and_creates_policy_definition(self) -> None:
        self.assertIn("targetScope = 'subscription'", self.main)
        self.assertIn("Microsoft.Resources/resourceGroups@", self.main)
        self.assertIn("Microsoft.Authorization/policyDefinitions@", self.main)
        self.assertIn("name: 'az900-required-tags-audit'", self.main)
        self.assertIn("effect: 'audit'", self.main)
        self.assertIn("mode: 'Indexed'", self.main)
        for tag in ("environment", "owner", "costCenter"):
            with self.subTest(tag=tag):
                self.assertIn(f"tags[\\'{tag}\\']", self.main)
        self.assertIn("module governance 'governance.bicep'", self.main)
        self.assertIn("policyDefinitionId: requiredTagsAuditDefinition.id", self.main)

    def test_bicep_build_when_cli_is_available(self) -> None:
        az = shutil.which("az")
        if az is None:
            self.skipTest("Azure CLI is not installed")
        env = os.environ.copy()
        env["AZURE_CORE_COLLECT_TELEMETRY"] = "false"
        result = subprocess.run(
            [az, "bicep", "build", "--file", "main.bicep", "--stdout"],
            cwd=LAB,
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        output = result.stdout + result.stderr
        if result.returncode != 0 and re.search(r"Bicep CLI not found|az bicep install", output):
            self.skipTest("Bicep CLI is not installed")
        self.assertEqual(result.returncode, 0, output[-2000:])
        self.assertIn("subscriptionDeploymentTemplate.json", result.stdout)
        self.assertIn('"resources"', result.stdout)

    def test_governance_module_creates_assignment_storages_and_locks(self) -> None:
        self.assertIn("Microsoft.Authorization/policyAssignments@", self.governance)
        self.assertIn("name: 'az900tag-audit'", self.governance)
        self.assertIn("enforcementMode: 'Default'", self.governance)
        self.assertEqual(len(re.findall(r"Microsoft\.Storage/storageAccounts@", self.governance)), 2)
        self.assertEqual(len(re.findall(r"Microsoft\.Authorization/locks@", self.governance)), 1)
        self.assertIn("scope: compliantStorage", self.governance)
        self.assertNotIn("scope: resourceGroup()", self.governance)
        self.assertIn("level: 'CanNotDelete'", self.governance)
        self.assertIn("az lock create", self.readme)
        self.assertIn("--name lock-rg-delete", self.readme)

        compliant = resource_block(self.governance, "resource compliantStorage ")
        self.assertIn("tags: union(requiredTags", compliant)
        required_tags = re.search(r"var requiredTags = \{(.*?)\n\}", self.governance, re.S)[1]
        for tag in ("environment", "owner", "costCenter"):
            with self.subTest(compliant_tag=tag):
                self.assertIn(f"{tag}:", required_tags)
        noncompliant = resource_block(self.governance, "resource nonCompliantStorage ")
        tags = between(noncompliant, "tags: {", "}")
        self.assertIn("environment", tags)
        self.assertNotIn("owner:", tags)
        self.assertNotIn("costCenter:", tags)

    def test_outputs_match_readme_variables(self) -> None:
        outputs = set(re.findall(r"^output (\w+) ", self.main, re.M))
        expected = {
            "resourceGroupName",
            "compliantStorageAccountName",
            "nonCompliantStorageAccountName",
            "policyAssignmentName",
            "policyAssignmentScope",
            "policyDefinitionName",
        }
        self.assertEqual(outputs, expected)
        for output_name, variable in (
            ("resourceGroupName", "RG"),
            ("compliantStorageAccountName", "GOOD_SA"),
            ("nonCompliantStorageAccountName", "BAD_SA"),
            ("policyAssignmentName", "ASSIGNMENT"),
            ("policyAssignmentScope", "SCOPE"),
        ):
            with self.subTest(output=output_name):
                self.assertIn(f"{variable}=$(out {output_name})", self.readme)

    def test_readme_covers_required_learning_flow(self) -> None:
        for section in (
            "## 学習目標", "## 構成図", "### 課金の目安", "## 構築手順", "## 演習手順",
            "## トラブルシュート", "## 削除"):
            with self.subTest(section=section):
                self.assertIn(section, self.readme)
        for term in (
            "Azure Policy", "タグ", "リソースロック", "コンプライアンス", "Audit", "Deny",
            "az policy state trigger-scan", "az policy state list", "az lock delete",
            "az group delete", "az policy definition delete"):
            with self.subTest(term=term):
                self.assertIn(term, self.readme)

    def test_owner_input_is_direct_assignment_for_paste_safety(self) -> None:
        step2 = between(self.readme, "### 2. 変数を決めてプロバイダーを登録する", "### 3. デプロイする")
        self.assertIn("OWNER=student01", step2)
        self.assertNotIn("read -rp", step2)
        self.assertIn("貼り付ける前に", step2)

    def test_policy_state_queries_do_not_use_case_sensitive_type_filter(self) -> None:
        self.assertNotIn("contains(resourceId, 'storageAccounts')", self.readme)
        self.assertGreaterEqual(
            self.readme.count('--query "[].{resource:resourceId,state:complianceState,policy:policyAssignmentName}"'),
            2,
        )

    def test_storage_lock_list_uses_storage_scope(self) -> None:
        step6 = between(self.readme, "### 6. リソースロックを確かめる", "### 7. ポリシーの割り当てと定義を見る")
        lock_list = between(step6, "az lock list", "```")
        self.assertIn('--resource "$GOOD_SA"', lock_list)
        self.assertIn("--resource-type Microsoft.Storage/storageAccounts", lock_list)
        self.assertNotIn('az lock list -g "$RG"', lock_list)

    def test_incremental_tag_option_uses_one_spelling(self) -> None:
        step9 = between(self.readme, "### 9. 非準拠リソースを修復する", "### 10. AuditとDenyの違いを整理する")
        self.assertNotIn("`-i`", step9)
        self.assertGreaterEqual(step9.count("--is-incremental"), 2)

    def test_cleanup_order_includes_assignment_locks_group_definition_and_history(self) -> None:
        section = self.readme[self.readme.index("\n## 削除\n"):]
        positions = [section.index(command) for command in (
            'az lock delete --name lock-rg-delete --resource-group "$RG"',
            "az lock delete \\\n        --name lock-storage-delete",
            'az policy assignment delete --name "$ASSIGNMENT" --resource-group "$RG"',
            'az group delete --name "$RG" --yes',
            'az policy definition delete --name "$DEFINITION"',
            'az deployment sub delete --name "$DEPLOYMENT"',
            "az deployment sub list",
        )]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("--resource-type Microsoft.Storage/storageAccounts", section)
        self.assertIn("カスタムポリシー定義はリソースグループではなくサブスクリプションに作られる", section)
        self.assertIn("az policy assignment list", section)
        self.assertIn("az policy definition list", section)

    def test_cleanup_does_not_depend_on_deployment_outputs(self) -> None:
        section = self.readme[self.readme.index("\n## 削除\n"):self.readme.index("\n## トラブルシュート\n")]
        self.assertIn('RG="rg-${PREFIX}"', section)
        self.assertIn("ASSIGNMENT=az900tag-audit", section)
        self.assertIn("DEFINITION=az900-required-tags-audit", section)
        self.assertIn('az storage account list -g "$RG" --query "[].name" -o tsv', section)
        self.assertIn('az policy assignment delete --name "$ASSIGNMENT" --resource-group "$RG"', section)
        self.assertIn('az deployment sub delete --name "$DEPLOYMENT"', section)
        self.assertNotIn("out()", section)
        self.assertNotIn("$(out ", section)
        self.assertNotIn("GOOD_SA=$(out", section)
        self.assertNotIn("SCOPE=$(out", section)

    def test_leftover_assignment_search_includes_child_scopes(self) -> None:
        section = self.readme[self.readme.index("### 7. ポリシー定義の削除が失敗する"):]
        command = between(section, "az policy assignment list", "```")
        self.assertIn("--disable-scope-strict-match", command)

    def test_diagram_contains_resources_and_connected_edges(self) -> None:
        ids = [cell.get("id") for cell in self.cells]
        self.assertEqual(len(ids), len(set(ids)))
        edges = {}
        for cell in self.cells:
            if cell.get("edge") == "1":
                with self.subTest(edge=cell.get("id")):
                    self.assertIn(cell.get("source"), ids)
                    self.assertIn(cell.get("target"), ids)
                edges[(cell.get("source"), cell.get("target"))] = html.unescape(cell.get("value", ""))
        self.assertIn(("assignment", "compliance"), edges)
        self.assertIn(("learner", "compliance"), edges)
        self.assertIn("③ 状態確認・タグ修正", edges[("learner", "compliance")])
        self.assertIn(("rglock", "rgscope"), edges)
        self.assertIn(("learner", "rgscope"), edges)
        self.assertIn("② 削除を止める", edges[("rglock", "rgscope")])
        self.assertIn("④ 最後にロック解除と削除", edges[("learner", "rgscope")])
        for label in (
            "az900-required-tags-audit", "az900tag-audit", "stok", "stbad",
            "lock-storage-delete", "lock-rg-delete", "コンプライアンス確認", "削除対象スコープ"):
            with self.subTest(label=label):
                self.assertIn(label, self.diagram)
        raw = read("architecture.drawio")
        self.assertNotIn("stok<自動生成>", raw)
        self.assertIn("stok&amp;lt;自動生成&amp;gt;", raw)
        self.assertIn("rg-&amp;lt;prefix&amp;gt;", raw)

    def test_mermaid_avoids_edges_to_subgraph_and_matches_drawio_cleanup_flow(self) -> None:
        match = re.search(r"```mermaid\n(.*?)\n```", self.readme, re.S)
        self.assertIsNotNone(match)
        mermaid = match[1]
        self.assertIn("rglock -.->|② 削除を止める| rgscope", mermaid)
        self.assertIn("learner -->|④ 最後にロック解除と削除| rgscope", mermaid)
        self.assertIn("assignment -->|評価結果| compliance", mermaid)
        self.assertIn("learner -->|③ 状態確認・タグ修正| compliance", mermaid)
        lines = mermaid.splitlines()
        self.assertNotIn("  rglock -.->|② 削除を止める| rg", lines)
        self.assertNotIn("  learner -->|④ 最後にロック解除と削除| rg", lines)
        self.assertIn("削除対象スコープ", self.diagram)

    def test_diagram_is_text_drawio_without_exported_binary(self) -> None:
        self.assertNotIn("architecture.png", self.readme)
        self.assertFalse((LAB / "architecture.png").exists())

    def test_shell_variables_are_defined(self) -> None:
        code = "\n".join(re.findall(r"```bash\n(.*?)```", self.readme, re.S))
        used = set(re.findall(r"\$\{?([A-Z][A-Z_]+)", code))
        defined = set(re.findall(r"(?:^|[\s(;'])([A-Z][A-Z_]+)=", code, re.M))
        defined |= set(re.findall(r'\bread -rp "[^"]*" ([A-Z_]+)', code))
        self.assertEqual(used - defined, set())

    def test_bash_blocks_are_valid_syntax(self) -> None:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("bash is not installed")
        blocks = re.findall(r"```bash\n(.*?)```", self.readme, re.S)
        self.assertGreater(len(blocks), 10)
        for index, block in enumerate(blocks, 1):
            with self.subTest(block=index):
                result = subprocess.run(
                    [bash, "-n"], input=block, text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_policy_queries_use_flattened_cli_output(self) -> None:
        self.assertIn("policyDefinitionId:policyDefinitionId", self.readme)
        self.assertIn("displayName:displayName,mode:mode,rule:policyRule", self.readme)
        self.assertNotIn("properties.policyDefinitionId", self.readme)
        self.assertNotIn("properties.policyRule", self.readme)

    def test_catalog_and_course_index_link_to_lab(self) -> None:
        row = "| Azure | [AZ-900](azure/az900/) | [policy-governance-bicep](azure/az900/policy-governance-bicep/) | ハンズオン(Bicep) | あり |"
        self.assertIn(row, self.top_readme)
        self.assertIn("[AZ-900 Azure Fundamentalsの配布資料とハンズオン](azure/az900/)", self.top_readme)
        self.assertIn("[policy-governance-bicep](policy-governance-bicep/)", self.az900_readme)
        self.assertTrue((REPO_ROOT / "azure" / "az900" / "policy-governance-bicep").is_dir())

    def test_relative_links_exist(self) -> None:
        for readme in (LAB / "README.md", REPO_ROOT / "azure" / "az900" / "README.md"):
            links = re.findall(r"\]\(([^)\s]+)\)", readme.read_text(encoding="utf-8"))
            self.assertTrue(links)
            for link in links:
                if link.startswith(("https://", "#")):
                    continue
                target = link.split("#", 1)[0]
                with self.subTest(readme=readme.parent.name, link=link):
                    self.assertTrue((readme.parent / target).exists())

    def test_no_secrets_account_ids_or_unfinished_text(self) -> None:
        patterns = {
            "GUID": r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b",
            "メールアドレス": r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}",
            "秘密鍵": r"BEGIN [A-Z ]*PRIVATE KEY",
            "公開鍵": r"ssh-(?:rsa|ed25519) AAAA",
            "アクセスキー": r"(?i)(accountkey|accesskey|clientsecret|password)\s*=",
            "未記入": r"TODO|FIXME|TBD|要記入",
        }
        for name in FILES:
            text = read(name)
            for label, pattern in patterns.items():
                with self.subTest(file=name, kind=label):
                    self.assertIsNone(re.search(pattern, text))
            with self.subTest(file=name, kind="編集残渣"):
                self.assertNotRegex(text, r"(?m)^EOF$")

    def test_no_hardcoded_external_environment_values(self) -> None:
        self.assertNotIn("subscription()", self.main)
        self.assertNotIn("subscription().subscriptionId", self.main)
        self.assertNotIn("/subscriptions/", self.main + self.governance)
        self.assertNotIn("az login --tenant", self.readme)
        self.assertIn("param location string", self.main)
        self.assertNotIn("location: 'japaneast'", self.main + self.governance)


if __name__ == "__main__":
    unittest.main()
