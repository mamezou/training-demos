"""check_azure_cleanup_steps.py の単体テスト。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import check_azure_cleanup_steps as checker
from check_azure_cleanup_steps import check, code_commands

VAULT_BICEP = "resource vault 'Microsoft.RecoveryServices/vaults@2024-04-01' = {}\n"
DISABLE = "az backup protection disable -g rg \\\n  --delete-backup-data true --yes"
VAULT_COMMANDS = (DISABLE, "az backup item list", "az backup vault delete",
                  "az group delete -n rg", "az group exists -n rg")


def block(*commands: str) -> str:
    return "## 削除\n\n```bash\n" + "\n".join(commands) + "\n```\n"


class AzureCleanupStepsTest(unittest.TestCase):
    def run_check(self, files: dict[str, str]) -> tuple[list[str], int]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return check([root], root)

    def test_each_kind_needs_its_own_command(self) -> None:
        for source, text, command in (
            ("versions.tf", "", "terraform destroy"),
            ("versions.tf", "", "terraform -chdir=infra destroy"),
            ("main.bicep", "", "az group delete -n rg"),
        ):
            with self.subTest(source=source, command=command):
                files = {f"lab/{source}": text, "lab/README.md": block(command)}
                self.assertEqual(self.run_check(files), ([], 1))
                files["lab/README.md"] = block("echo done")
                self.assertEqual(len(self.run_check(files)[0]), 1)

    def test_prose_and_comments_are_not_steps(self) -> None:
        for readme in ("`terraform destroy`で消す\n", block("# terraform destroy"),
                       block("echo ok # terraform destroy")):
            with self.subTest(readme=readme):
                problems, _ = self.run_check({"lab/versions.tf": "", "lab/README.md": readme})
                self.assertEqual(len(problems), 1)

    def test_readme_of_parent_directory_is_used(self) -> None:
        self.assertEqual(self.run_check({
            "lab/infra/versions.tf": "", "lab/README.md": block("terraform destroy")}), ([], 1))

    def test_missing_readme(self) -> None:
        problems, _ = self.run_check({"lab/versions.tf": "", "README.md": block("terraform destroy")})
        self.assertEqual(len(problems), 1)
        self.assertIn("README.md がない", problems[0])

    def test_vault_steps_in_order(self) -> None:
        files = {"lab/main.bicep": VAULT_BICEP, "lab/README.md": block(*VAULT_COMMANDS)}
        self.assertEqual(self.run_check(files), ([], 1))

    def test_vault_steps_missing_or_out_of_order(self) -> None:
        group_first = ("az group delete -n rg",) + VAULT_COMMANDS[:3] + VAULT_COMMANDS[4:]
        keeps_data = ("az backup protection disable -g rg",) + VAULT_COMMANDS[1:]
        without_check = VAULT_COMMANDS[:-1]
        for commands in (group_first, keeps_data, without_check):
            with self.subTest(commands=commands):
                problems, _ = self.run_check(
                    {"lab/main.bicep": VAULT_BICEP, "lab/README.md": block(*commands)})
                self.assertEqual(len(problems), 1)

    def test_generated_files_are_skipped(self) -> None:
        self.assertEqual(self.run_check({
            "lab/.terraform/main.bicep": "", "lab/node_modules/main.bicep": ""}), ([], 0))

    def test_code_commands_handles_indented_fences(self) -> None:
        text = "1. 手順\n   ```bash\n   az a \\\n     --b\n   ```\n本文\n~~~\nc\n~~~\n"
        self.assertEqual(code_commands(text), ["az a  --b", "c"])

    def test_repository_has_no_missing_azure_cleanup_steps(self) -> None:
        problems, count = checker.check([checker.DEFAULT_TARGET])
        self.assertEqual(problems, [])
        self.assertGreater(count, 0)


if __name__ == "__main__":
    unittest.main()
