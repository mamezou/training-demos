"""aws/secrets-manager-rotation の教材のテスト。

AWS と DB には接続しない。テンプレートに埋め込んだ関数を、偽の Secrets Manager と MySQL で動かす。
"""

import json
import re
import ssl
import subprocess
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

import check_cleanup_steps
import check_deprecated_runtimes
from check_oidc_aws_deploy import SECRETS

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws/secrets-manager-rotation"
LAB_LINK = "aws/secrets-manager-rotation/"
LAB_FILES = ("README.md", "architecture.drawio", "template.yaml")
ARN = "lab-secret"
STEPS = ("createSecret", "setSecret", "testSecret", "finishSecret")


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


def references(value):
    """参照している論理 ID とパラメータ名を返す。AWS:: で始まる疑似パラメータは除く。"""
    names = set()
    for key, child in walk(value):
        if key == "!Ref":
            names.add(child)
        elif key == "!GetAtt":
            names.add(child.split(".")[0])
        elif key == "!Sub":
            names.update(name.split(".")[0] for name in re.findall(r"\$\{([^}]+)\}", child))
        elif key == "DependsOn":
            names.update(child)
    return {name for name in names if not name.startswith("AWS::")}


class NotFound(Exception):
    pass


class MySQLError(Exception):
    pass


class OperationalError(MySQLError):
    pass


class InterfaceError(MySQLError):
    pass


class FakeSecretsManager:
    exceptions = types.SimpleNamespace(ResourceNotFoundException=NotFound)

    def __init__(self):
        secret = {"username": "labadmin", "password": "old", "host": "db", "port": 3306}
        self.values = {"v1": json.dumps(secret)}
        # RotateSecret は、値のない新バージョンに AWSPENDING を付けてから関数を呼ぶ
        self.stages = {"v1": ["AWSCURRENT"], "v2": ["AWSPENDING"]}
        self.metadata = {"RotationEnabled": True}
        self.generated = 0

    def describe_secret(self, SecretId):
        return {**self.metadata, "VersionIdsToStages": {k: list(v) for k, v in self.stages.items()}}

    def get_secret_value(self, SecretId, VersionStage="AWSCURRENT", VersionId=None):
        for version, stages in self.stages.items():
            if VersionStage in stages and VersionId in (None, version) and version in self.values:
                return {"SecretString": self.values[version], "VersionId": version}
        raise NotFound

    def get_random_password(self, **_):
        self.generated += 1
        return {"RandomPassword": f"new{self.generated}"}

    def put_secret_value(self, SecretId, ClientRequestToken, SecretString, VersionStages):
        self.values[ClientRequestToken] = SecretString
        self.stages[ClientRequestToken] = list(VersionStages)

    def update_secret_version_stage(self, SecretId, VersionStage, MoveToVersionId, RemoveFromVersionId):
        self.stages[RemoveFromVersionId] = ["AWSPREVIOUS"]
        self.stages[MoveToVersionId].append(VersionStage)

    def password(self, version):
        return json.loads(self.values[version])["password"]


class FakeMySQL:
    """1 ユーザーだけの MySQL。

    error を設定すると接続が、before_change / after_change を設定すると変更の直前 / 直後が、その例外で失敗する。
    """

    def __init__(self):
        self.password = "old"
        self.error = self.before_change = self.after_change = None
        self.changes = 0
        self.err = types.SimpleNamespace(MySQLError=MySQLError, OperationalError=OperationalError)

    def connect(self, password, **_):
        if self.error:
            raise self.error
        if password != self.password:
            raise OperationalError(1045, "Access denied")
        connection = MagicMock()
        connection.__enter__.return_value = connection
        # MagicMock の __exit__ は既定で偽を返すので、with の中の例外は外へ伝わる
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = self.execute
        cursor.fetchone.return_value = ("labadmin@%",)
        return connection

    def execute(self, sql, args=()):
        if sql.startswith("ALTER USER"):
            if self.before_change:
                raise self.before_change
            (self.password,) = args
            self.changes += 1
            if self.after_change:
                raise self.after_change


class SecretsManagerRotationLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(LAB / "README.md")
        cls.cleanup = check_cleanup_steps.cleanup_section(cls.readme)
        (cls.template,) = check_cleanup_steps.load_documents(LAB / "template.yaml")
        cls.resources = cls.template["Resources"]

    def load(self, logical_id):
        """埋め込みコードを偽のモジュールで読み込み、(handler, 偽 Secrets Manager, 偽 MySQL) を返す。"""
        sm, db = FakeSecretsManager(), FakeMySQL()
        context = MagicMock(verify_flags=0)
        for patcher in (
            patch.dict("sys.modules", {
                "boto3": types.SimpleNamespace(client=lambda _, **__: sm), "pymysql": db,
                "botocore": types.ModuleType("botocore"),
                "botocore.config": types.SimpleNamespace(Config=dict),
            }),
            patch.dict("os.environ", {"SECRET_ARN": ARN}),
            patch("ssl.create_default_context", return_value=context),
            patch("builtins.print"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        namespace = {}
        code = self.resources[logical_id]["Properties"]["Code"]["ZipFile"]
        exec(compile(code, logical_id, "exec"), namespace)
        return namespace["handler"], sm, db

    @staticmethod
    def event(step, token="v2"):
        return {"SecretId": ARN, "ClientRequestToken": token, "Step": step}

    def test_rotation_changes_database_and_labels(self):
        handler, sm, db = self.load("RotationFunction")
        for step in STEPS:
            handler(self.event(step), None)
        self.assertEqual(db.password, "new1")
        self.assertEqual(sm.password("v2"), "new1")
        self.assertIn("AWSCURRENT", sm.stages["v2"])
        self.assertEqual(sm.stages["v1"], ["AWSPREVIOUS"])
        # 接続先などの、パスワード以外の項目は引き継ぐ
        self.assertEqual(json.loads(sm.values["v2"])["host"], "db")

    def test_retry_does_not_change_the_password_again(self):
        handler, sm, db = self.load("RotationFunction")
        for step in ("createSecret", "setSecret", *STEPS, *STEPS):
            handler(self.event(step), None)
        self.assertEqual((sm.generated, db.changes), (1, 1))

    def test_connection_failure_is_not_treated_as_wrong_password(self):
        for error in (OperationalError(2003, "unreachable"), InterfaceError(0, "closed"),
                      ssl.SSLError("handshake failed")):
            with self.subTest(error=error):
                handler, _, db = self.load("RotationFunction")
                handler(self.event("createSecret"), None)
                db.error = error
                with self.assertRaises(type(error)):
                    handler(self.event("setSecret"), None)
                self.assertEqual(db.changes, 0)
                # 復旧後の再実行で、最後まで進める
                db.error = None
                for step in STEPS:
                    handler(self.event(step), None)
                self.assertEqual((db.password, db.changes), ("new1", 1))

    def test_lost_reply_after_password_change_is_success(self):
        for error in (OperationalError(2013, "lost connection"), InterfaceError(0, "closed"),
                      ssl.SSLError("connection closed")):
            with self.subTest(error=error):
                handler, sm, db = self.load("RotationFunction")
                db.after_change = error
                for step in STEPS:
                    handler(self.event(step), None)
                self.assertEqual((db.password, db.changes), ("new1", 1))
                self.assertIn("AWSCURRENT", sm.stages["v2"])

    def test_failed_password_change_is_reported(self):
        handler, sm, db = self.load("RotationFunction")
        handler(self.event("createSecret"), None)
        db.before_change = OperationalError(2013, "lost connection")
        with self.assertRaises(OperationalError) as caught:
            handler(self.event("setSecret"), None)
        self.assertEqual(caught.exception.args[0], 2013)
        self.assertEqual(db.password, "old")
        self.assertEqual(sm.stages["v1"], ["AWSCURRENT"])

    def test_pending_password_must_work_before_finishing(self):
        handler, sm, _ = self.load("RotationFunction")
        handler(self.event("createSecret"), None)
        with self.assertRaises(OperationalError):
            handler(self.event("testSecret"), None)
        self.assertEqual(sm.stages["v1"], ["AWSCURRENT"])

    def test_unexpected_versions_are_rejected(self):
        handler, sm, _ = self.load("RotationFunction")
        sm.stages["old"] = ["AWSPREVIOUS"]
        for token in ("missing", "old"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                handler(self.event("createSecret", token), None)

    def test_rotation_must_be_enabled(self):
        for metadata in ({"RotationEnabled": False}, {}):
            for step in STEPS:
                with self.subTest(metadata=metadata, step=step):
                    handler, sm, db = self.load("RotationFunction")
                    sm.metadata = metadata
                    with self.assertRaisesRegex(ValueError, "not enabled"):
                        handler(self.event(step), None)
                    self.assertEqual((sm.generated, db.changes), (0, 0))

    def test_invalid_step_is_rejected(self):
        handler, sm, db = self.load("RotationFunction")
        for step in ("deleteSecret", "createsecret", "", None):
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, "Invalid step"):
                handler(self.event(step), None)
        self.assertEqual((sm.generated, db.changes), (0, 0))

    def load_with_previous(self, db_password, **changes):
        """AWSPREVIOUS があり、AWSPENDING を作った直後の状態を返す。"""
        handler, sm, db = self.load("RotationFunction")
        previous = {**json.loads(sm.values["v1"]), "password": "older", **changes}
        sm.values["v0"] = json.dumps({k: v for k, v in previous.items() if v is not None})
        sm.stages["v0"] = ["AWSPREVIOUS"]
        db.password = db_password
        handler(self.event("createSecret"), None)
        return handler, sm, db

    def test_previous_password_recovers_the_rotation(self):
        handler, sm, db = self.load_with_previous("older")
        for step in STEPS[1:]:
            handler(self.event(step), None)
        self.assertEqual((db.password, db.changes), ("new1", 1))
        self.assertIn("AWSCURRENT", sm.stages["v2"])

    def test_previous_is_not_used_while_current_works(self):
        handler, sm, db = self.load_with_previous("old")
        with patch.object(sm, "get_secret_value", wraps=sm.get_secret_value) as get:
            handler(self.event("setSecret"), None)
        self.assertNotIn("AWSPREVIOUS", [call.kwargs["VersionStage"] for call in get.call_args_list])
        self.assertEqual((db.password, db.changes), ("new1", 1))

    def test_previous_for_another_target_is_not_used(self):
        # host のない版は、SecretAttachment が接続先を書き込む前のもの
        for changes in ({"host": "other"}, {"username": "other"}, {"host": None}):
            with self.subTest(changes=changes):
                handler, _, db = self.load_with_previous("older", **changes)
                with self.assertRaises(OperationalError) as caught:
                    handler(self.event("setSecret"), None)
                self.assertEqual(caught.exception.args[0], 1045)
                self.assertEqual((db.password, db.changes), ("older", 0))

    def test_no_working_password_is_reported(self):
        for has_previous in (True, False):
            with self.subTest(has_previous=has_previous):
                handler, sm, db = self.load_with_previous("unknown")
                if not has_previous:
                    del sm.stages["v0"]
                with self.assertRaises(OperationalError) as caught:
                    handler(self.event("setSecret"), None)
                self.assertEqual(caught.exception.args[0], 1045)
                self.assertEqual((db.password, db.changes), ("unknown", 0))

    def test_inline_code_fits_the_cloudformation_limit(self):
        for name in ("RotationFunction", "AppFunction"):
            with self.subTest(name=name):
                code = self.resources[name]["Properties"]["Code"]["ZipFile"]
                self.assertLess(len(code.encode()), 4096)

    def test_app_reports_version_without_password(self):
        handler, _, _ = self.load("AppFunction")
        self.assertEqual(handler({}, None),
                         {"login": "ok", "user": "labadmin@%", "secretVersion": "v1"})

    def test_template_references_are_defined(self):
        names = set(self.resources) | set(self.template["Parameters"])
        for logical_id, resource in self.resources.items():
            with self.subTest(logical_id=logical_id):
                self.assertLessEqual(references(resource), names)

    def test_first_rotation_waits_for_everything_it_uses(self):
        def created_before(name):
            found, queue = set(), [name]
            while queue:
                new = (references(self.resources[queue.pop()]) & set(self.resources)) - found
                found |= new
                queue.extend(new)
            return found

        self.assertIn("DbSecret", created_before("Database"))
        self.assertIn("Database", created_before("SecretAttachment"))
        self.assertLessEqual(
            {"DbSecret", "Database", "SecretAttachment", "RotationFunction", "RotationPermission",
             "SecretsManagerEndpoint"}, created_before("RotationSchedule"))

    def test_rotated_user_is_the_master_user(self):
        generated = self.resources["DbSecret"]["Properties"]["GenerateSecretString"]
        user = json.loads(generated["SecretStringTemplate"])["username"]
        self.assertIn(f"**マスターユーザー** `{user}`", self.readme)
        for prop, key in (("MasterUsername", "username"), ("MasterUserPassword", "password")):
            with self.subTest(prop=prop):
                self.assertEqual(
                    self.resources["Database"]["Properties"][prop],
                    {"!Sub": "{{resolve:secretsmanager:${DbSecret}:SecretString:" + key + "}}"})

    def test_secrets_manager_can_invoke_the_rotation_function(self):
        permission = self.resources["RotationPermission"]["Properties"]
        self.assertEqual(permission["FunctionName"], {"!GetAtt": "RotationFunction.Arn"})
        self.assertEqual(permission["Action"], "lambda:InvokeFunction")
        self.assertEqual(permission["Principal"], "secretsmanager.amazonaws.com")
        self.assertEqual(permission["SourceAccount"], {"!Ref": "AWS::AccountId"})

    def test_cost_totals_match_the_table(self):
        rows = re.findall(r"^\|.*\| ([\d.]+) \| ([\d.]+) \|$", self.readme, re.M)
        self.assertEqual(len(rows), 5)
        hourly = sum(float(row[0]) for row in rows)
        monthly = sum(float(row[1]) for row in rows)
        self.assertIn(f"| **合計** | | **{hourly:.4f}** | **{monthly:.2f}** |", self.readme)
        for hour, month in rows:
            with self.subTest(month=month):
                self.assertAlmostEqual(float(month) / 730, float(hour), delta=0.0001)
        self.assertIn(f"1 時間あたり約 {hourly:.3f} USD、消し忘れると 1 か月で約 {monthly:.0f} USD", self.readme)
        (row,) = [line for line in read(REPO_ROOT / "README.md").splitlines()
                  if line.startswith("|") and LAB_LINK in line]
        self.assertIn(f"1 時間約 {hourly:.3f} USD", row)

    def test_schedule_and_encryption(self):
        schedule = self.resources["RotationSchedule"]
        self.assertEqual(schedule["Type"], "AWS::SecretsManager::RotationSchedule")
        self.assertEqual(schedule["Properties"]["SecretId"], {"!Ref": "DbSecret"})
        self.assertEqual(schedule["Properties"]["RotationLambdaARN"], {"!GetAtt": "RotationFunction.Arn"})
        self.assertEqual(schedule["Properties"]["RotateImmediatelyOnUpdate"], "true")
        self.assertEqual(schedule["Properties"]["RotationRules"], {"AutomaticallyAfterDays": "30"})
        self.assertLessEqual({"RotationPermission", "SecretAttachment", "SecretsManagerEndpoint"},
                             set(schedule["DependsOn"]))
        self.assertEqual(self.resources["DbSecret"]["Properties"]["KmsKeyId"],
                         {"!GetAtt": "SecretKey.Arn"})
        self.assertEqual(self.resources["SecretKey"]["Properties"]["EnableKeyRotation"], "true")
        for role, actions in (("RotationRole", ["kms:Decrypt", "kms:GenerateDataKey"]),
                              ("AppRole", "kms:Decrypt")):
            with self.subTest(role=role):
                (policy,) = self.resources[role]["Properties"]["Policies"]
                (statement,) = [s for s in policy["PolicyDocument"]["Statement"] if "kms:" in str(s["Action"])]
                self.assertEqual(statement["Action"], actions)
                self.assertEqual(statement["Resource"], {"!GetAtt": "SecretKey.Arn"})
                self.assertEqual(statement["Condition"]["StringEquals"],
                                 {"kms:EncryptionContext:SecretARN": {"!Ref": "DbSecret"}})

    def test_key_is_usable_only_through_secrets_manager(self):
        statements = self.resources["SecretKey"]["Properties"]["KeyPolicy"]["Statement"]
        admin, use = statements
        # 管理用の許可に、暗号化・復号の操作を含めない
        for action in admin["Action"]:
            with self.subTest(action=action):
                self.assertNotRegex(action, r"^kms:(\*|Encrypt|Decrypt|Generate|ReEncrypt)")
        self.assertIn("kms:Put*", admin["Action"])  # キーポリシーを変更できなくなるのを防ぐ
        self.assertEqual(use["Action"], ["kms:Decrypt", "kms:GenerateDataKey"])
        self.assertEqual(use["Condition"]["StringEquals"],
                         {"kms:ViaService": {"!Sub": "secretsmanager.${AWS::Region}.amazonaws.com"}})

    def test_functions_share_the_endpoint_subnet(self):
        endpoint = self.resources["SecretsManagerEndpoint"]["Properties"]["SubnetIds"]
        for name in ("RotationFunction", "AppFunction"):
            with self.subTest(name=name):
                self.assertEqual(self.resources[name]["Properties"]["VpcConfig"]["SubnetIds"], endpoint)

    def test_runtimes_are_current_and_match_the_layer(self):
        runtimes = {r["Properties"]["Runtime"] for r in self.resources.values()
                    if r["Type"] == "AWS::Lambda::Function"}
        self.assertEqual(runtimes, set(re.findall(r"--compatible-runtimes (\S+)", self.readme)))
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])

    def test_database_is_private_and_leaves_no_snapshot(self):
        database = self.resources["Database"]
        self.assertEqual(database["DeletionPolicy"], "Delete")
        self.assertEqual(database["Properties"]["BackupRetentionPeriod"], "0")
        self.assertEqual(database["Properties"]["PubliclyAccessible"], "false")
        candidates, warnings, _, count = check_cleanup_steps.check(LAB)
        self.assertEqual((candidates, warnings, count), ([], [], 1))

    def test_cleanup_order_and_coverage(self):
        order = [self.cleanup.index(text) for text in (
            "export STACK=", "export LAYER_NAME=", "SECRET_ARN=$(", "KEY_ID=$(", "DB_ID=$(", "VPC_ID=$(",
            "aws cloudformation delete-stack", "aws cloudformation wait stack-delete-complete",
            "aws lambda delete-layer-version", "aws cloudformation describe-stacks",
            "aws rds describe-db-instances", "aws rds describe-db-snapshots", "aws ec2 describe-vpcs",
            "aws secretsmanager describe-secret", "aws lambda list-layer-versions --layer-name \"$LAYER_NAME\" --query",
            "aws logs describe-log-groups", "aws kms describe-key",
        )]
        self.assertEqual(order, sorted(order))
        for name in ("AWS_REGION", "STACK", "LAYER_NAME"):
            with self.subTest(name=name):
                values = re.findall(rf"^ *export {name}=(\S+)$", self.readme, re.M)
                self.assertEqual(len(values), 2)
                self.assertEqual(len(set(values)), 1)

    def test_readme_commands(self):
        used = set(re.findall(r"\$\(resource (\w+)\)", self.readme))
        self.assertTrue(used)
        self.assertLessEqual(used, set(self.resources))
        blocks = re.findall(r"^ *```bash\n(.*?)^ *```", self.readme, re.S | re.M)
        self.assertGreater(len(blocks), 10)
        for number, block in enumerate(blocks, 1):
            with self.subTest(block=number):
                result = subprocess.run(["bash", "-n"], input=block, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_secret_or_account_id(self):
        for path in (REPO_ROOT / "README.md", *(LAB / name for name in LAB_FILES)):
            for label, pattern in SECRETS.items():
                with self.subTest(path=path.name, label=label):
                    self.assertIsNone(pattern.search(read(path)))

    def test_catalog_and_links(self):
        rows = [row for row in read(REPO_ROOT / "README.md").splitlines()
                if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**要削除**", rows[0])
        for link in re.findall(r"\]\(([^)#\s]+)", self.readme):
            if "://" not in link:
                with self.subTest(link=link):
                    self.assertTrue((LAB / link).exists())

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
        # README の mermaid 図と、矢印の向きもラベルも同じにする
        nodes = {"sm": "secret", "kms": "kms", "rot": "rotation", "app": "app", "ep": "endpoint", "db": "db"}
        mermaid = re.findall(r'^  (\w+) (?:--|-\.) "([^"]+)" (?:-->|\.->) (\w+)$', self.readme, re.M)
        self.assertEqual(
            sorted((nodes[source], label, nodes[target]) for source, label, target in mermaid),
            sorted((edge.get("source"), edge.get("value"), edge.get("target")) for edge in edges))


if __name__ == "__main__":
    unittest.main()
