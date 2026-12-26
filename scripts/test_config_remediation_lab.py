"""aws/config-remediation-lab の教材の整合性テスト。

AWS には接続しない。テンプレートの安全性、手順書との対応、既存レコーダーの判定、
自作 runbook のスクリプトの動作を確かめる。
"""

import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

import check_cleanup_steps
import check_deprecated_runtimes
from check_oidc_aws_deploy import SECRETS

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws/config-remediation-lab"
LAB_LINK = "aws/config-remediation-lab/"
LAB_FILES = ("README.md", "architecture.drawio", "template.yaml")
RECORDER_RESOURCES = {"DeliveryBucket", "DeliveryBucketPolicy", "RecorderRole", "ConfigRecorder",
                      "DeliveryChannel"}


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


class ConfigRemediationLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(LAB / "README.md")
        cls.cleanup = check_cleanup_steps.cleanup_section(cls.readme)
        cls.blocks = re.findall(r"^```bash\n(.*?)^```", cls.readme, re.S | re.M)
        (cls.template,) = check_cleanup_steps.load_documents(LAB / "template.yaml")
        cls.resources = cls.template["Resources"]
        cls.runbook = yaml.safe_load(cls.resources["SshRunbook"]["Properties"]["Content"])

    def properties(self, logical_id):
        return self.resources[logical_id]["Properties"]

    def statements(self, role):
        (policy,) = self.properties(role)["Policies"]
        return policy["PolicyDocument"]["Statement"]

    def test_no_secret_or_unfinished_text(self):
        for name in LAB_FILES:
            text = read(LAB / name)
            self.assertNotRegex(text, r"TODO|FIXME|TBD|未記入")
            for label, pattern in SECRETS.items():
                with self.subTest(name=name, label=label):
                    self.assertIsNone(pattern.search(text))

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
            elif key == "DependsOn":
                used, defined = {value} if isinstance(value, str) else set(value), set(self.resources)
            elif key == "Condition" and isinstance(value, str):
                used, defined = {value}, conditions
            else:
                continue
            used = {name for name in used if not name.startswith("AWS::")}
            with self.subTest(key=key, value=value):
                self.assertLessEqual(used, defined)

    def test_recorder_is_created_only_when_chosen(self):
        # 既定値がないので、既存レコーダーの判定を飛ばしてデプロイできない
        self.assertNotIn("Default", self.template["Parameters"]["CreateRecorder"])
        conditional = {name for name, resource in self.resources.items()
                       if resource.get("Condition") == "CreatesRecorder"}
        self.assertEqual(conditional, RECORDER_RESOURCES)
        # 既存レコーダーの上書きと、レコーダーと配信チャネルの待ち合いを防ぐ
        for name, other in (("ConfigRecorder", "DeliveryChannel"), ("DeliveryChannel", "ConfigRecorder")):
            self.assertNotIn("Name", self.properties(name))
            self.assertNotIn(other, self.resources[name].get("DependsOn", ""))
        # 条件付きのリソースを、条件なしのリソースから参照しない
        for name in set(self.resources) - RECORDER_RESOURCES:
            for key, value in walk(self.properties(name)):
                if key in ("!Ref", "!GetAtt", "!Sub"):
                    with self.subTest(name=name, value=value):
                        self.assertFalse(any(r in value for r in RECORDER_RESOURCES))

    def test_recorder_covers_the_evaluated_types(self):
        group = self.properties("ConfigRecorder")["RecordingGroup"]
        self.assertEqual(group["AllSupported"], "false")
        self.assertEqual(set(group["ResourceTypes"]), {"AWS::EC2::SecurityGroup", "AWS::S3::Bucket"})

    def test_rules_are_scoped_to_lab_resources(self):
        expected = {
            "SshRule": ("INCOMING_SSH_DISABLED", "AWS::EC2::SecurityGroup",
                        {"!GetAtt": "LabSecurityGroup.GroupId"}),
            "VersioningRule": ("S3_BUCKET_VERSIONING_ENABLED", "AWS::S3::Bucket", {"!Ref": "LabBucket"}),
        }
        rules = {name for name, r in self.resources.items() if r["Type"] == "AWS::Config::ConfigRule"}
        self.assertEqual(rules, set(expected))
        for name, (identifier, resource_type, resource_id) in expected.items():
            with self.subTest(name=name):
                rule = self.properties(name)
                self.assertEqual(rule["Source"], {"Owner": "AWS", "SourceIdentifier": identifier})
                self.assertEqual(rule["Scope"], {"ComplianceResourceTypes": [resource_type],
                                                 "ComplianceResourceId": resource_id})

    def test_remediation_is_manual_until_switched(self):
        self.assertEqual(self.template["Parameters"]["RemediationMode"]["Default"], "manual")
        expected = {
            "SshRemediation": ("SshRule", {"!Ref": "SshRunbook"}, "GroupId", "SshRemediationRole"),
            "VersioningRemediation": ("VersioningRule", "AWS-ConfigureS3BucketVersioning", "BucketName",
                                      "VersioningRemediationRole"),
        }
        for name, (rule, target, resource_parameter, role) in expected.items():
            with self.subTest(name=name):
                remediation = self.properties(name)
                self.assertEqual(remediation["ConfigRuleName"], {"!Ref": rule})
                self.assertEqual(remediation["TargetId"], target)
                self.assertEqual(remediation["Automatic"], {"!If": ["IsAutomatic", "true", "false"]})
                self.assertEqual(remediation["Parameters"][resource_parameter],
                                 {"ResourceValue": {"Value": "RESOURCE_ID"}})
                self.assertEqual(remediation["Parameters"]["AutomationAssumeRole"],
                                 {"StaticValue": {"Values": [{"!GetAtt": f"{role}.Arn"}]}})

    def test_remediation_roles_can_change_only_lab_resources(self):
        describe, revoke = self.statements("SshRemediationRole")
        self.assertEqual(describe["Action"], "ec2:DescribeSecurityGroups")
        self.assertEqual(revoke["Action"], "ec2:RevokeSecurityGroupIngress")
        self.assertTrue(revoke["Resource"]["!Sub"].endswith(":security-group/${LabSecurityGroup.GroupId}"))
        (versioning,) = self.statements("VersioningRemediationRole")
        self.assertEqual(versioning["Resource"], {"!GetAtt": "LabBucket.Arn"})
        for role in ("SshRemediationRole", "VersioningRemediationRole"):
            self.assertNotIn("ManagedPolicyArns", self.properties(role))

    def test_noncompliant_resources_are_isolated(self):
        (ingress,) = self.properties("LabSecurityGroup")["SecurityGroupIngress"]
        self.assertEqual((ingress["FromPort"], ingress["ToPort"], ingress["CidrIp"]),
                         ("22", "22", "0.0.0.0/0"))
        self.assertEqual(self.properties("LabSecurityGroup")["VpcId"], {"!Ref": "LabVpc"})
        ec2 = {r["Type"] for r in self.resources.values() if r["Type"].startswith("AWS::EC2::")}
        self.assertEqual(ec2, {"AWS::EC2::VPC", "AWS::EC2::SecurityGroup"})
        self.assertNotIn("VersioningConfiguration", self.properties("LabBucket"))
        for name in ("LabBucket", "DeliveryBucket"):
            block = self.properties(name)["PublicAccessBlockConfiguration"]
            self.assertEqual((len(block), set(block.values())), (4, {"true"}))

    def run_runbook(self, permissions):
        (step,) = self.runbook["mainSteps"]
        ec2 = Mock()
        ec2.describe_security_groups.return_value = {"SecurityGroups": [{"IpPermissions": permissions}]}
        namespace = {}
        with patch.dict("sys.modules", {"boto3": Mock(client=Mock(return_value=ec2))}):
            exec(step["inputs"]["Script"], namespace)
            result = namespace[step["inputs"]["Handler"]]({"GroupId": "sg-0"}, None)
        return ec2.revoke_security_group_ingress, result

    def test_runbook_removes_only_public_ssh(self):
        ssh = {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22}
        revoke, result = self.run_runbook([
            {**ssh, "IpRanges": [{"CidrIp": "0.0.0.0/0", "Description": "open"}, {"CidrIp": "10.0.0.0/8"}],
             "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
            {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {"IpProtocol": "-1", "IpRanges": [{"CidrIp": "10.0.0.0/8"}]},
        ])
        revoke.assert_called_once_with(GroupId="sg-0", IpPermissions=[
            {**ssh, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {**ssh, "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
        ])
        self.assertEqual(result, {"RevokedRules": 2})

    def test_runbook_succeeds_when_already_fixed(self):
        revoke, result = self.run_runbook([])
        revoke.assert_not_called()
        self.assertEqual(result, {"RevokedRules": 0})

    def test_runbook_parameters_match_remediation(self):
        self.assertEqual(set(self.runbook["parameters"]),
                         set(self.properties("SshRemediation")["Parameters"]))

    def test_existing_recorder_decision(self):
        (block,) = [b for b in self.blocks if "unset CREATE_RECORDER" in b]
        stub = """aws() {
          case "$2" in
          describe-configuration-recorders) printf '%s' "$STUB_RECORDER" ;;
          describe-delivery-channels) printf '%s' "$STUB_CHANNEL" ;;
          esac
          return "$STUB_CODE"
        }
        """
        for recorder, channel, code, expected in (
            ("", "", "0", "CreateRecorder=true"),
            ("default", "default", "0", "CreateRecorder=false"),
            ("default", "", "0", "CreateRecorder=中断"),
            ("", "default", "0", "CreateRecorder=中断"),
            ("", "", "254", "CreateRecorder=中断(確認に失敗)"),
        ):
            with self.subTest(recorder=recorder, channel=channel, code=code):
                result = subprocess.run(
                    ["bash", "-c", stub + block], capture_output=True, encoding="utf-8",
                    env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8", "STUB_RECORDER": recorder,
                         "STUB_CHANNEL": channel, "STUB_CODE": code})
                self.assertEqual(result.stdout.splitlines()[-1], expected, result.stderr)

    def test_bash_blocks_are_syntactically_valid(self):
        self.assertGreater(len(self.blocks), 15)
        for number, block in enumerate(self.blocks, 1):
            with self.subTest(block=number):
                result = subprocess.run(["bash", "-n"], input=block, capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_parameters_and_outputs_in_readme_exist(self):
        overrides = re.findall(r"--parameter-overrides (\w+)=(\S+)", self.readme)
        self.assertEqual([name for name, _ in overrides], ["CreateRecorder", "RemediationMode"])
        self.assertEqual(overrides[1][1], "automatic")
        used = set(re.findall(r"\$\(output (\w+)\)", self.readme))
        self.assertTrue(used)
        self.assertLessEqual(used, set(self.template["Outputs"]))

    def test_steps_are_in_order(self):
        order = [self.readme.index(text) for text in (
            "## 学習目標", "## 前提条件", "describe-configuration-recorders", "CreateRecorder=\"${CREATE_RECORDER:?",
            "### 5. 非準拠を検出する", "aws configservice start-remediation-execution",
            "### 7. 準拠に変わったことを確かめる", "RemediationMode=automatic\n",
            "aws ec2 authorize-security-group-ingress", "## トラブルシュート", "## 削除\n",
        )]
        self.assertEqual(order, sorted(order))

    def test_cleanup_is_complete_and_keeps_existing_recorder(self):
        candidates, warnings, _, count = check_cleanup_steps.check(LAB)
        self.assertEqual((candidates, warnings, count), ([], [], 1))
        order = [self.cleanup.index(command) for command in (
            "case \"$CREATE_RECORDER\" in\ntrue)",
            "aws configservice stop-configuration-recorder",
            'aws s3 rm "s3://${DELIVERY_BUCKET:?}" --recursive',
            "\nfalse) echo",
            'aws cloudformation delete-stack --stack-name "$STACK"',
            "aws cloudformation wait stack-delete-complete",
            "aws configservice describe-config-rules",
        )]
        self.assertEqual(order, sorted(order))
        for logical_id in re.findall(r"--logical-resource-id (\w+)", self.cleanup):
            self.assertIn(logical_id, self.resources)
        for name in ("AWS_REGION", "STACK"):
            values = re.findall(rf"^export {name}=(\S+)$", self.readme, re.M)
            self.assertEqual((len(values), len(set(values))), (2, 1))

    def test_relative_links_and_catalog(self):
        for link in re.findall(r"\]\(([^)#\s]+)", self.readme):
            if "://" not in link:
                with self.subTest(link=link):
                    self.assertTrue((LAB / link).exists())
        lines = [line for line in read(REPO_ROOT / "README.md").splitlines() if LAB_LINK in line]
        self.assertEqual([line[0] for line in lines], ["-", "|"])
        self.assertIn("**要削除**", lines[1])
        # 「あり(SVG)」は SVG がある教材だけに使う
        diagram = "あり(SVG)" if (LAB / "architecture.svg").exists() else "あり"
        self.assertEqual(lines[1].split("|")[5].strip(), diagram)

    def test_delivery_does_not_depend_on_acl(self):
        # ACL を無効にしたバケットへの配信を、ACL ヘッダーの有無に依存させない
        rules = self.properties("DeliveryBucket")["OwnershipControls"]["Rules"]
        self.assertEqual(rules, [{"ObjectOwnership": "BucketOwnerEnforced"}])
        for name in ("DeliveryBucketPolicy", "RecorderRole"):
            with self.subTest(name=name):
                self.assertNotIn("s3:x-amz-acl", {key for key, _ in walk(self.properties(name))})
        # 条件を外しても、書き込めるのは自分のアカウントの Config 用のパスだけ
        (delivery,) = [s for s in self.properties("DeliveryBucketPolicy")["PolicyDocument"]["Statement"]
                       if s["Sid"] == "ConfigDelivery"]
        path = {"!Sub": "${DeliveryBucket.Arn}/AWSLogs/${AWS::AccountId}/Config/*"}
        self.assertEqual(delivery["Resource"], path)
        self.assertEqual(delivery["Condition"],
                         {"StringEquals": {"aws:SourceAccount": {"!Ref": "AWS::AccountId"}}})
        (put,) = [s for s in self.statements("RecorderRole") if s["Action"] == "s3:PutObject"]
        self.assertEqual(put["Resource"], path)

    def test_bucket_count_works_on_old_cli(self):
        # --region は送信先を決めるだけで、バケットを絞るのは --bucket-region
        self.assertIn('list-buckets --region "$AWS_REGION" --bucket-region "$AWS_REGION"', self.readme)
        # --bucket-region を使えない AWS CLI でも手順が止まらない
        self.assertIn('aws s3api list-buckets --query "length(Buckets)" --output json\n', self.blocks)

    def test_service_linked_recorders_are_excluded(self):
        # recordingScope は課金の区分なので、PAID のサービスリンクレコーダーを除けない
        self.assertIn("'ConfigurationRecorders[?servicePrincipal==`null`].name'", self.readme)
        self.assertNotIn("recordingScope", self.readme)
        # 既存レコーダーの確認では、判定で見つけたものだけを表示する
        self.assertEqual(self.readme.count('--configuration-recorder-names "$RECORDERS"'), 2)

    def test_stack_state_is_checked_before_switching(self):
        step = self.readme.split("### 8. ")[1].split("### 9. ")[0]
        self.assertLess(step.index("StackStatus"), step.index("RemediationMode=automatic\n"))
        self.assertIn("ROLLBACK_COMPLETE", step)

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
