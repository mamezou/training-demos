"""check_cleanup_steps.py の単体テスト。最小のテンプレートと README を一時ディレクトリに作って検査する。"""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import check_cleanup_steps as checker

BUCKET = """\
Resources:
  DataBucket:
    Type: AWS::S3::Bucket
"""


class CheckCleanupStepsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "aws"
        self.root.mkdir()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def run_check(self, template, cleanup="スタックを削除する。"):
        """(終了コード, 標準出力, 標準エラー) を返す。"""
        self.write("demo/template.yaml", template)
        self.write("demo/README.md", f"# デモ\n\n## 削除\n\n{cleanup}\n")
        return self.run_main()

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checker.main([str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_missing_step_is_reported_with_details(self):
        code, out, _ = self.run_check(BUCKET)
        self.assertEqual(code, 1)
        self.assertIn("aws/demo/template.yaml: DataBucket (AWS::S3::Bucket): バケットにオブジェクトが残っていると", out)
        self.assertIn("aws/demo/README.md の削除手順に記載がない", out)

    def test_documented_by_logical_id_or_type(self):
        for cleanup in ("DataBucket を空にする。", "ResourceType=='AWS::S3::Bucket' で名前を調べて消す。"):
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(BUCKET, cleanup)[0], 0)

    def test_documented_by_resource_name(self):
        template = BUCKET + "    Properties:\n      BucketName: my-bucket\n"
        self.assertEqual(self.run_check(template, "aws s3 rb s3://my-bucket --force")[0], 0)
        self.assertEqual(self.run_check(template, "aws s3 rb s3://my-bucket-logs --force")[0], 1)

    def test_documented_by_parameter_default(self):
        template = (
            "Parameters:\n  DataName:\n    Type: String\n    Default: my-bucket\n"
            + BUCKET
            + "    Properties:\n      BucketName: !Ref DataName\n"
        )
        self.assertEqual(self.run_check(template, "aws s3 rb s3://my-bucket --force")[0], 0)

    def test_generic_service_name_is_not_enough(self):
        self.assertEqual(self.run_check(BUCKET, "aws s3 rb s3://<your-bucket-name> --force")[0], 1)

    def test_retain(self):
        for policy in ("Retain", "RetainExceptOnCreate"):
            with self.subTest(policy):
                template = f"Resources:\n  UserTable:\n    Type: AWS::DynamoDB::Table\n    DeletionPolicy: {policy}\n"
                code, out, _ = self.run_check(template)
                self.assertEqual(code, 1)
                self.assertIn(f"UserTable (AWS::DynamoDB::Table): DeletionPolicy が {policy} なので", out)
                self.assertEqual(self.run_check(template, "残った UserTable を削除する。")[0], 0)

    def test_deletion_policy_function_is_reported(self):
        template = (
            "Resources:\n  UserTable:\n    Type: AWS::DynamoDB::Table\n"
            "    DeletionPolicy: !If [IsProd, Retain, Delete]\n"
        )
        code, out, _ = self.run_check(template)
        self.assertEqual(code, 1)
        self.assertIn("DeletionPolicy が関数で指定され", out)

    def test_name_without_operation_is_not_enough(self):
        cases = (
            "スタックを削除すると DataBucket も消えます。",
            "スタックを削除すると DataBucket も削除されます。",
            "DataBucket はスタックを削除すると消えます。",
            "DataBucket を確認し、スタックを削除する。",
            "DataBucket は、スタックを削除する前に確認する。",
            "DataBucket を空にする必要はありません。",
            "DataBucket は削除しません。",
            "Do not delete DataBucket.",
            "Delete the stack and DataBucket is gone.",
            "aws s3 ls s3://DataBucket",
        )
        for cleanup in cases:
            with self.subTest(cleanup):
                code, out, _ = self.run_check(BUCKET, cleanup)
                self.assertEqual(code, 1)
                self.assertIn("名前はあるが、空にする・削除する手順として読み取れない", out)

    def test_operation_wordings(self):
        cases = (
            "DataBucket の中身をすべて削除してください。",
            "DataBucket は、スタックを削除する前に空にする。",
            "DataBucket を開き、オブジェクトを削除する。",
            "DataBucket を空にしてから、スタックを削除する。",
            "| DataBucket | 空にする |",
            "### DataBucket の削除",
            "Empty DataBucket before deleting the stack.",
            "aws s3api delete-bucket --bucket DataBucket",
        )
        for cleanup in cases:
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(BUCKET, cleanup)[0], 0)

    def test_each_resource_of_same_type_needs_a_step(self):
        template = BUCKET + "  LogBucket:\n    Type: AWS::S3::Bucket\n"
        for cleanup in ("DataBucket を空にする。", "LogBucket を確認し、DataBucket を空にする。"):
            with self.subTest(cleanup):
                code, out, _ = self.run_check(template, cleanup)
                self.assertEqual(code, 1)
                self.assertIn("LogBucket (AWS::S3::Bucket)", out)
                self.assertNotIn("DataBucket (AWS::S3::Bucket)", out)
        code, out, _ = self.run_check(template, "AWS::S3::Bucket を調べて消す。")
        self.assertEqual(code, 1)
        self.assertIn("漏れの候補 2 件", out)
        self.assertEqual(self.run_check(template, "DataBucket と LogBucket を空にする。")[0], 0)

    def test_type_is_ambiguous_across_templates_sharing_readme(self):
        self.write("demo/other.yaml", "Resources:\n  LogBucket:\n    Type: AWS::S3::Bucket\n")
        code, out, _ = self.run_check(BUCKET, "AWS::S3::Bucket を調べて消す。")
        self.assertEqual(code, 1)
        self.assertIn("漏れの候補 2 件", out)

    def test_variable_holding_the_name(self):
        lookup = (
            "BUCKET=$(aws cloudformation describe-stack-resource --stack-name demo \\\n"
            "  --logical-resource-id DataBucket --query StackResourceDetail.PhysicalResourceId --output text)\n"
        )
        self.assertEqual(self.run_check(BUCKET, f"```bash\n{lookup}```")[0], 1)
        self.assertEqual(self.run_check(BUCKET, f'```bash\n{lookup}aws s3 rb "s3://$BUCKET" --force\n```')[0], 0)

    def test_generic_logical_id_must_be_quoted(self):
        cases = (
            ("Bucket", "AWS::S3::Bucket"),
            ("Table", "AWS::DynamoDB::Table"),
            ("DynamoDB", "AWS::DynamoDB::Table"),
            ("LogGroup", "AWS::Logs::LogGroup"),
        )
        for logical_id, resource_type in cases:
            with self.subTest(logical_id):
                template = f"Resources:\n  {logical_id}:\n    Type: {resource_type}\n    DeletionPolicy: Retain\n"
                code, out, _ = self.run_check(template, f"別の {logical_id} を削除する。")
                self.assertEqual(code, 1)
                self.assertIn(f"`{logical_id}` のように囲む", out)
                self.assertNotIn(f"{resource_type} など", out)
                self.assertEqual(self.run_check(template, f"論理 ID が `{logical_id}` のものを削除する。")[0], 0)

    def test_s3_express_directory_bucket(self):
        template = "Resources:\n  FastStore:\n    Type: AWS::S3Express::DirectoryBucket\n"
        self.assertEqual(self.run_check(template)[0], 1)
        self.assertEqual(self.run_check(template, "FastStore を空にする。")[0], 0)

    def test_generic_resource_name_is_not_matched(self):
        template = BUCKET + "    Properties:\n      BucketName: data\n"
        self.assertEqual(self.run_check(template, "data を確認する。")[0], 1)

    def test_snapshot_needs_snapshot_step(self):
        template = "Resources:\n  AppDb:\n    Type: AWS::RDS::DBInstance\n    DeletionPolicy: Snapshot\n"
        self.assertEqual(self.run_check(template, "AppDb を削除する。")[0], 1)
        self.assertEqual(self.run_check(template, "AppDb のスナップショットを削除する。")[0], 0)
        command = "```bash\naws rds delete-db-snapshot \\\n  --db-snapshot-identifier <AppDb の識別子>\n```"
        self.assertEqual(self.run_check(template, command)[0], 0)

    def test_snapshot_is_judged_per_resource(self):
        template = "Resources:\n  AppDb:\n    Type: AWS::RDS::DBInstance\n  LogDb:\n    Type: AWS::RDS::DBInstance\n"
        code, out, _ = self.run_check(template, "AppDb のスナップショットを削除する。LogDb を削除する。")
        self.assertEqual(code, 1)
        self.assertIn("LogDb (AWS::RDS::DBInstance)", out)
        self.assertNotIn("AppDb (AWS::RDS::DBInstance)", out)

    def test_snapshot_in_resource_name_is_not_a_snapshot_step(self):
        template = "Resources:\n  SnapshotDb:\n    Type: AWS::RDS::DBInstance\n"
        self.assertEqual(self.run_check(template, "SnapshotDb を削除する。")[0], 1)

    def test_rds_default_policy_is_snapshot(self):
        template = "Resources:\n  Db:\n    Type: AWS::RDS::DBInstance\n"
        code, out, _ = self.run_check(template)
        self.assertEqual(code, 1)
        self.assertIn("省略時の既定値が Snapshot", out)
        self.assertEqual(self.run_check(template + "    DeletionPolicy: Delete\n")[0], 0)
        member = template + "    Properties:\n      DBClusterIdentifier: !Ref Cluster\n"
        self.assertEqual(self.run_check(member)[0], 0)

    def test_rds_cluster_default_policy_is_snapshot(self):
        template = "Resources:\n  AppCluster:\n    Type: AWS::RDS::DBCluster\n"
        code, out, _ = self.run_check(template)
        self.assertEqual(code, 1)
        self.assertIn("AppCluster (AWS::RDS::DBCluster): DeletionPolicy の省略時の既定値が Snapshot", out)
        self.assertEqual(self.run_check(template + "    DeletionPolicy: Delete\n")[0], 0)

    def test_ecr_repository(self):
        template = "Resources:\n  Repo:\n    Type: AWS::ECR::Repository\n"
        self.assertEqual(self.run_check(template)[0], 1)
        self.assertEqual(self.run_check(template + "    Properties:\n      EmptyOnDelete: true\n")[0], 0)

    def test_no_target_resource_with_short_form_functions(self):
        template = """\
AWSTemplateFormatVersion: 2010-09-09
Resources:
  Subnet:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref Vpc
      AvailabilityZone: !Select [0, !GetAZs ]
      Tags:
        - Key: Name
          Value: !Sub
            - "${Prefix}-subnet"
            - Prefix: !GetAtt Vpc.VpcId
"""
        code, out, err = self.run_check(template)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("テンプレート 1 件を検査: 漏れの候補 0 件", out)

    def test_unparsable_files_are_warned(self):
        self.write("demo/broken.json", '{"Resources": {')
        code, _, err = self.run_check("Resources: [")
        self.assertEqual(code, 3)
        self.assertIn("警告: aws/demo/template.yaml: 解析できない", err)
        self.assertIn("警告: aws/demo/broken.json: 解析できない", err)

    def test_unparsable_non_template_does_not_affect_exit_code(self):
        self.write("demo/chart/templates/service.yaml", "kind: Service\nmetadata:\n  name: {{ .Values.name }}\n")
        code, out, err = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("警告: aws/demo/chart/templates/service.yaml: 解析できない", err)
        self.assertIn("終了コードには影響しない", err)
        self.assertIn("テンプレート 0 件を検査", out)

    def test_multi_document_yaml(self):
        self.write("demo/k8s.yaml", "kind: Service\n---\nkind: Deployment\n")
        code, out, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("テンプレート 0 件を検査", out)

    def test_uppercase_suffix(self):
        self.write("demo/a.YAML", BUCKET)
        self.write("demo/b.JSON", '{"Resources": {"LogBucket": {"Type": "AWS::S3::Bucket"}}}')
        code, out, err = self.run_main()
        self.assertEqual((code, err), (1, ""))
        self.assertIn("テンプレート 2 件を検査: 漏れの候補 2 件", out)

    def test_unparsable_resource_is_warned(self):
        template = BUCKET + "  Fn::ForEach::Buckets:\n    - Name\n"
        code, _, err = self.run_check(template)
        self.assertEqual(code, 1)
        self.assertIn("Fn::ForEach::Buckets はリソースとして解析できない", err)
        self.assertEqual(self.run_check(template, "DataBucket を空にする。")[0], 3)

    def test_json_empty_on_delete(self):
        self.write(
            "demo/template.json",
            '{"Resources": {"AppRepo": {"Type": "AWS::ECR::Repository", "Properties": {"EmptyOnDelete": true}}}}',
        )
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("テンプレート 1 件を検査", out)

    def test_template_suffix_accepts_yaml_and_json(self):
        self.write("demo/a.template", BUCKET)
        self.write("demo/b.template", '{"Resources": {"LogBucket": {"Type": "AWS::S3::Bucket"}}}')
        code, out, err = self.run_main()
        self.assertEqual((code, err), (1, ""))
        self.assertIn("aws/demo/a.template: DataBucket", out)
        self.assertIn("aws/demo/b.template: LogBucket", out)

    def test_cleanup_heading(self):
        cleanup = (
            "削除",
            "**削除手順**",
            "5. 削除（必須）",
            "リソースを削除する",
            "デモの片付け",
            "🧹 クリーンアップ",
            "Cleanup",
            "Delete the stack",
            "Cleaning up",
            "Clean up your resources",
        )
        other = ("削除保護の設定", "DeletionPolicy について", "Delete protection", "規則を削除して戻す")
        for heading in cleanup + other:
            with self.subTest(heading):
                self.assertEqual(checker.is_cleanup_heading(heading), heading in cleanup)

    def test_mention_under_unrelated_delete_heading_is_ignored(self):
        self.write("demo/template.yaml", BUCKET)
        self.write("demo/README.md", "## 削除保護の設定\n\nDataBucket\n\n## 削除\n\nスタックを削除する。\n")
        self.assertEqual(self.run_main()[0], 1)

    def test_json_template(self):
        self.write("demo/template.json", '{"Resources": {"Data": {"Type": "AWS::S3::Bucket"}}}')
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("README.md が見つからない", out)

    def test_nearest_readme_is_used(self):
        self.write("demo/sub/template.yaml", BUCKET)
        self.write("demo/README.md", "## 削除\n\nDataBucket を空にする。\n")
        self.assertEqual(self.run_main()[0], 0)
        self.write("demo/sub/README.md", "## 削除\n\nスタックを削除する。\n")
        self.assertEqual(self.run_main()[0], 1)

    def test_parent_readme_is_used_when_nearest_has_no_cleanup_heading(self):
        self.write("demo/sub/template.yaml", BUCKET)
        self.write("demo/sub/README.md", "## 構成\n\nDataBucket\n")
        self.write("demo/README.md", "## 削除\n\nDataBucket を空にする。\n")
        self.assertEqual(self.run_main()[0], 0)
        self.write("demo/README.md", "## 削除\n\nスタックを削除する。\n")
        self.assertIn("aws/demo/README.md の削除手順に記載がない", self.run_main()[1])
        self.write("demo/README.md", "## 構成\n")
        self.assertIn("aws/demo/sub/README.md に削除手順の見出しがない", self.run_main()[1])

    def test_setext_heading(self):
        self.write("demo/template.yaml", BUCKET)
        self.write("demo/README.md", "デモ\n====\n\n削除\n----\n\nDataBucket を空にする。\n\n参考\n----\n")
        self.assertEqual(self.run_main()[0], 0)
        self.write("demo/README.md", "削除\n----\n\nスタック\n\n参考\n----\n\nDataBucket を空にする。\n")
        self.assertEqual(self.run_main()[0], 1)

    def test_s3_metadata_deletions_do_not_delete_bucket(self):
        cases = (
            "aws s3api delete-bucket-tagging --bucket DataBucket",
            "aws s3api delete-bucket-policy --bucket DataBucket",
            "aws s3api delete-bucket-cors --bucket DataBucket",
            "aws s3api delete-bucket-encryption --bucket DataBucket",
            "aws s3api delete-bucket-lifecycle --bucket DataBucket",
            "aws s3api delete-object-tagging --bucket DataBucket --key index.html",
        )
        for cleanup in cases:
            with self.subTest(cleanup):
                code, out, _ = self.run_check(BUCKET, cleanup)
                self.assertEqual(code, 1)
                self.assertIn("名前はあるが、空にする・削除する手順として読み取れない", out)

    def test_s3_bucket_removal_commands(self):
        valid_cases = (
            "aws s3 rb s3://DataBucket --force",
            "aws s3api delete-bucket --bucket DataBucket",
            "aws s3 rm s3://DataBucket --recursive",
        )
        for cleanup in valid_cases:
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(BUCKET, cleanup)[0], 0)
        invalid_cases = (
            "aws s3 rm s3://DataBucket",
            "aws cloudformation delete-stack --stack-name demo",
            "terraform destroy -auto-approve",
            "cdk destroy --force",
        )
        for cleanup in invalid_cases:
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(BUCKET, cleanup)[0], 1)

    def test_retained_s3_bucket_requires_bucket_deletion(self):
        for policy in ("Retain", "RetainExceptOnCreate"):
            template = BUCKET + f"    DeletionPolicy: {policy}\n"
            insufficient = (
                "aws cloudformation delete-stack --stack-name demo",
                "aws s3 rm s3://DataBucket --recursive",
                "DataBucket を空にする。",
                "DataBucket のオブジェクトを削除する。",
                "Empty DataBucket.",
                "Delete DataBucket objects.",
                "Delete DataBucket contents.",
                "Remove DataBucket objects.",
                "Delete DataBucket's objects.",
            )
            for cleanup in insufficient:
                with self.subTest((policy, "insufficient", cleanup)):
                    self.assertEqual(self.run_check(template, cleanup)[0], 1)
            sufficient = (
                "aws s3 rb s3://DataBucket --force",
                "aws s3api delete-bucket --bucket DataBucket",
                "DataBucket を削除する。",
                "Delete DataBucket.",
            )
            for cleanup in sufficient:
                with self.subTest((policy, "sufficient", cleanup)):
                    self.assertEqual(self.run_check(template, cleanup)[0], 0)

    def test_final_snapshot_creation_is_not_snapshot_cleanup(self):
        template = "Resources:\n  AppDb:\n    Type: AWS::RDS::DBInstance\n    DeletionPolicy: Snapshot\n"
        cleanup = (
            "aws rds delete-db-instance --db-instance-identifier AppDb "
            "--final-db-snapshot-identifier AppDb-final"
        )
        code, out, _ = self.run_check(template, cleanup)
        self.assertEqual(code, 1)
        self.assertIn("名前はあるが、スナップショットを削除する手順として読み取れない", out)

    def test_snapshot_cleanup_commands(self):
        instance = "Resources:\n  AppDb:\n    Type: AWS::RDS::DBInstance\n    DeletionPolicy: Snapshot\n"
        cases = (
            "aws rds delete-db-snapshot --db-snapshot-identifier <AppDb の識別子>",
            "aws rds delete-db-instance --db-instance-identifier AppDb --skip-final-snapshot",
        )
        for cleanup in cases:
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(instance, cleanup)[0], 0)

        cluster = "Resources:\n  AppCluster:\n    Type: AWS::RDS::DBCluster\n    DeletionPolicy: Snapshot\n"
        cases = (
            "aws rds delete-db-cluster-snapshot --db-cluster-snapshot-identifier <AppCluster の識別子>",
            "aws rds delete-db-cluster --db-cluster-identifier AppCluster --skip-final-snapshot",
        )
        for cleanup in cases:
            with self.subTest(cleanup):
                self.assertEqual(self.run_check(cluster, cleanup)[0], 0)

    def test_level_one_cleanup_heading(self):
        self.write("demo/template.yaml", BUCKET)
        for heading in ("# 削除", "# クリーンアップ", "# 片付け", "# Cleanup"):
            with self.subTest(heading):
                self.write("demo/README.md", f"{heading}\n\nDataBucket を空にする。\n")
                self.assertEqual(self.run_main()[0], 0)

    def test_repository_has_no_missing_steps(self):
        candidates, warnings, _, template_count = checker.check(checker.DEFAULT_ROOT)
        self.assertEqual([str(candidate) for candidate in candidates], [])
        self.assertEqual(warnings, [])
        self.assertGreater(template_count, 0)

    def test_mention_outside_cleanup_section_is_ignored(self):
        self.write("demo/template.yaml", BUCKET)
        self.write("demo/README.md", "## 構成\n\nDataBucket\n\n## 削除\n\nスタック\n\n## 参考\n\nDataBucket\n")
        self.assertEqual(self.run_main()[0], 1)

    def test_comment_in_code_block_does_not_end_section(self):
        cleanup = "```bash\n# バケットを空にする\naws s3 rm s3://DataBucket --recursive\n```"
        self.assertEqual(self.run_check(BUCKET, cleanup)[0], 0)


if __name__ == "__main__":
    unittest.main()
