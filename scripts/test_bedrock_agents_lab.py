"""aws/developing-genai/bedrock-agents-inventory-cfn の教材の整合性テスト。AWS には接続しない。"""

import importlib.util
import json
import logging
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

import check_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws/developing-genai/bedrock-agents-inventory-cfn"
LAB_LINK = "aws/developing-genai/bedrock-agents-inventory-cfn/"


def read(path):
    return path.read_text(encoding="utf-8")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


invoke_local = load_module("bedrock_agents_invoke_local", LAB / "scripts/invoke_local.py")
invoke_agent = load_module("bedrock_agents_invoke_agent", LAB / "scripts/invoke_agent.py")
app = invoke_local.app

SCHEMA = yaml.safe_load(read(LAB / "openapi.yaml"))
TEMPLATE = yaml.load(read(LAB / "template.yaml"), Loader=check_cleanup_steps.CfnLoader)
RESOURCES = TEMPLATE["Resources"]
OPERATIONS = {
    (method.upper(), path): operation
    for path, methods in SCHEMA["paths"].items()
    for method, operation in methods.items()
}


def statements(role):
    return [
        statement
        for policy in RESOURCES[role]["Properties"]["Policies"]
        for statement in policy["PolicyDocument"]["Statement"]
    ]


def model_choices():
    """選べるモデルの (推論プロファイルの ID, モデルの ID)。既定値と、README の切り替えのコマンドの値。"""
    names = ("InferenceProfileId", "FoundationModelId")
    default = tuple(TEMPLATE["Parameters"][name]["Default"] for name in names)
    readme = read(LAB / "README.md")
    values = [re.findall(rf"^\s+{name}=(\S+)", readme, re.M) for name in names]
    return [default, *zip(*values, strict=True)]


def as_list(value):
    return value if isinstance(value, list) else [value]


class LabTestCase(unittest.TestCase):
    def assert_matches_schema(self, value, schema):
        """値がスキーマどおりか。スキーマにない項目も誤りとする。"""
        if "$ref" in schema:
            schema = SCHEMA["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
        expected = {"object": dict, "array": list, "string": str, "integer": int}[schema["type"]]
        self.assertIs(type(value), expected)
        if expected is dict:
            self.assertLessEqual(set(schema["required"]), set(value))
            self.assertLessEqual(set(value), set(schema["properties"]))
            for key, item in value.items():
                self.assert_matches_schema(item, schema["properties"][key])
        elif expected is list:
            for item in value:
                self.assert_matches_schema(item, schema["items"])


class HandlerTest(LabTestCase):
    def setUp(self):
        original = app.table
        self.addCleanup(setattr, app, "table", original)
        self.tables = invoke_local.use_stub_tables()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def event(self, name, **changes):
        event = json.loads(read(LAB / f"events/{name}.json"))
        if "requestBody" in event:
            for item in event["requestBody"]["content"]["application/json"]["properties"]:
                item["value"] = changes.get(item["name"], item["value"])
        return event

    def invoke(self, event):
        """応答の形とスキーマとの一致を確かめ、(ステータス, body) を返す。"""
        result = app.handler(event, None)
        self.assertEqual(result["messageVersion"], "1.0")
        response = result["response"]
        for key in ("actionGroup", "apiPath", "httpMethod"):
            self.assertEqual(response[key], event[key])
        text = response["responseBody"]["application/json"]["body"]
        self.assertIsInstance(text, str)
        status, body = response["httpStatusCode"], json.loads(text)
        documented = OPERATIONS[event["httpMethod"], event["apiPath"]]["responses"]
        self.assertIn(str(status), documented)
        self.assert_matches_schema(body, documented[str(status)]["content"]["application/json"]["schema"])
        return status, body

    @property
    def requests(self):
        return self.tables["REQUESTS_TABLE"].records

    def test_list_items(self):
        status, body = self.invoke(self.event("list-items"))
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["itemId"] for item in body["items"]], ["CAM-01", "HST-01", "KBD-JP", "MON-27", "PC-14"]
        )

    def test_list_items_reads_all_pages(self):
        pages = {None: ("MON-27", "next"), "next": ("PC-14", None)}
        records = self.tables["ITEMS_TABLE"].records

        class PagedTable:
            def scan(self, ExclusiveStartKey=None):
                item_id, following = pages[ExclusiveStartKey]
                page = {"Items": [records[item_id]]}
                return page | ({"LastEvaluatedKey": following} if following else {})

        self.tables["ITEMS_TABLE"] = PagedTable()
        _, body = self.invoke(self.event("list-items"))
        self.assertEqual([item["itemId"] for item in body["items"]], ["MON-27", "PC-14"])

    def test_get_item_stock(self):
        status, body = self.invoke(self.event("get-item-stock"))
        self.assertEqual((status, body["itemId"], body["stock"]), (200, "MON-27", 8))

    def test_get_item_errors(self):
        event = self.event("get-item-stock")
        event["parameters"][0]["value"] = "NONE-1"
        self.assertEqual(self.invoke(event)[0], 404)
        event["parameters"] = []
        self.assertEqual(self.invoke(event)[0], 400)

    def test_create_request(self):
        status, body = self.invoke(self.event("create-request"))
        self.assertEqual((status, body["quantity"], body["status"]), (201, 2, "PENDING"))
        self.assertEqual(self.requests, {body["requestId"]: body})
        self.assertEqual(self.tables["ITEMS_TABLE"].records["MON-27"]["stock"], 8)

    def test_create_request_rejects_without_writing(self):
        cases = [
            ("create-request-out-of-stock", {}, 409, "INSUFFICIENT_STOCK"),
            ("create-request", {"quantity": "9"}, 409, "INSUFFICIENT_STOCK"),
            ("create-request", {"itemId": "NONE-1"}, 404, "ITEM_NOT_FOUND"),
            ("create-request", {"requesterId": "1234"}, 400, "INVALID_REQUESTER_ID"),
            ("create-request", {"reason": " "}, 400, "INVALID_REASON"),
            ("create-request", {"reason": "あ" * 201}, 400, "INVALID_REASON"),
            *(("create-request", {"quantity": value}, 400, "INVALID_QUANTITY")
              for value in ("0", "11", "-1", "1.5", "二", "")),
        ]
        for name, changes, status, code in cases:
            with self.subTest(name=name, changes=changes):
                actual, body = self.invoke(self.event(name, **changes))
                self.assertEqual((actual, body["error"]), (status, code))
        self.assertEqual(self.requests, {})

    def test_unknown_operation(self):
        event = self.event("list-items") | {"apiPath": "/unknown"}
        response = app.handler(event, None)["response"]
        self.assertEqual(response["httpStatusCode"], 404)

    def test_unexpected_error_does_not_leak_details(self):
        def broken(_name):
            raise RuntimeError("secret detail")

        app.table = broken
        status, body = self.invoke(self.event("list-items"))
        self.assertEqual(status, 500)
        self.assertNotIn("secret", json.dumps(body))


class SchemaTest(LabTestCase):
    def test_operations_match_routes(self):
        self.assertEqual(set(OPERATIONS), set(app.ROUTES))
        for key, operation in OPERATIONS.items():
            snake = re.sub(r"(?=[A-Z])", "_", operation["operationId"]).lower()
            self.assertEqual(app.ROUTES[key].__name__, snake)
            self.assertTrue(operation["description"])

    def test_sample_events_match_operations(self):
        covered = set()
        for path in sorted((LAB / "events").glob("*.json")):
            with self.subTest(path.name):
                event = json.loads(read(path))
                key = event["httpMethod"], event["apiPath"]
                covered.add(key)
                operation = OPERATIONS[key]
                self.assertEqual(
                    {p["name"] for p in event["parameters"]},
                    {p["name"] for p in operation.get("parameters", [])},
                )
                if "requestBody" in operation:
                    schema = operation["requestBody"]["content"]["application/json"]["schema"]
                    sent = event["requestBody"]["content"]["application/json"]["properties"]
                    self.assertEqual(
                        {p["name"]: p["type"] for p in sent},
                        {name: p["type"] for name, p in schema["properties"].items()},
                    )
        self.assertEqual(covered, set(OPERATIONS))

    def test_openapi_version_and_unsupported_fields(self):
        self.assertEqual(SCHEMA["openapi"], "3.0.0")
        self.assertNotRegex(read(LAB / "openapi.yaml"), r"(?m)^\s*enum:")

    def test_template_embeds_the_same_schema(self):
        (group,) = RESOURCES["InquiryAgent"]["Properties"]["ActionGroups"]
        self.assertEqual(group["ApiSchema"]["Payload"], read(LAB / "openapi.yaml"))


class TemplateTest(unittest.TestCase):
    def test_references_exist(self):
        known = set(RESOURCES) | set(TEMPLATE["Parameters"])

        def visit(node):
            if isinstance(node, list):
                for item in node:
                    visit(item)
            elif isinstance(node, dict):
                for key, value in node.items():
                    names = {
                        "!Ref": lambda: [value],
                        "!GetAtt": lambda: [value.split(".")[0]],
                        "!Sub": lambda: re.findall(r"\$\{([^}.]+)", value),
                    }.get(key, list)()
                    for name in names:
                        if not name.startswith("AWS::"):
                            self.assertIn(name, known)
                    visit(value)

        visit(RESOURCES)
        visit(TEMPLATE["Outputs"])

    def test_no_wildcard_permissions(self):
        for role in ("AgentRole", "ActionFunctionRole"):
            for statement in statements(role):
                with self.subTest(role=role, sid=statement["Sid"]):
                    self.assertNotIn("*", json.dumps(statement))

    def test_lambda_role_is_limited_to_its_resources(self):
        actual = {
            action: statement["Resource"]
            for statement in statements("ActionFunctionRole")
            for action in as_list(statement["Action"])
        }
        self.assertEqual(actual, {
            "dynamodb:GetItem": {"!GetAtt": "ItemsTable.Arn"},
            "dynamodb:Scan": {"!GetAtt": "ItemsTable.Arn"},
            "dynamodb:PutItem": {"!GetAtt": "RequestsTable.Arn"},
            "logs:CreateLogStream": {"!GetAtt": "ActionLogGroup.Arn"},
            "logs:PutLogEvents": {"!GetAtt": "ActionLogGroup.Arn"},
        })

    def test_agent_role_is_limited_to_the_model(self):
        for statement in statements("AgentRole"):
            for resource in as_list(statement["Resource"]):
                self.assertRegex(
                    resource["!Sub"],
                    r":inference-profile/\$\{InferenceProfileId\}$|::foundation-model/\$\{FoundationModelId\}$",
                )
            self.assertTrue(all(a.startswith("bedrock:") for a in as_list(statement["Action"])))

    def test_default_model(self):
        # モデルカードで Bedrock Agents への対応が Yes のモデル
        self.assertEqual(model_choices()[0], (
            "jp.anthropic.claude-haiku-4-5-20251001-v1:0", "anthropic.claude-haiku-4-5-20251001-v1:0",
        ))

    def test_agent_role_covers_every_model_choice(self):
        """どのモデルを選んでも、推論プロファイルと、東京と大阪のモデルを過不足なく許可するか。"""
        choices = model_choices()
        self.assertEqual({model.split(".")[0] for _, model in choices}, {"anthropic", "amazon"})
        by_sid = {statement["Sid"]: statement for statement in statements("AgentRole")}
        for profile, model in choices:
            with self.subTest(profile):
                self.assertRegex(profile, TEMPLATE["Parameters"]["InferenceProfileId"]["AllowedPattern"])
                self.assertEqual(profile, f"jp.{model}")

                def render(value):
                    for name, actual in {
                        "AWS::Partition": "aws", "AWS::Region": "ap-northeast-1", "AWS::AccountId": "ACCOUNT",
                        "InferenceProfileId": profile, "FoundationModelId": model,
                    }.items():
                        value = value.replace(f"${{{name}}}", actual)
                    return value

                def resources(sid):
                    return {render(item["!Sub"]) for item in as_list(by_sid[sid]["Resource"])}

                profile_arn = f"arn:aws:bedrock:ap-northeast-1:ACCOUNT:inference-profile/{profile}"
                model_arns = {
                    f"arn:aws:bedrock:{region}::foundation-model/{model}"
                    for region in ("ap-northeast-1", "ap-northeast-3")
                }
                self.assertEqual(resources("UseInferenceProfile"), {profile_arn})
                self.assertEqual(resources("InvokeModelThroughProfile"), model_arns)
                self.assertEqual(resources("ReadModelInformation"), model_arns)
                condition = by_sid["InvokeModelThroughProfile"]["Condition"]["StringEquals"]
                self.assertEqual(render(condition["bedrock:InferenceProfileArn"]["!Sub"]), profile_arn)
                foundation_model = RESOURCES["InquiryAgent"]["Properties"]["FoundationModel"]
                self.assertEqual(render(foundation_model["!Sub"]), profile_arn)

    def test_only_this_agent_can_invoke_the_function(self):
        permissions = [r for r in RESOURCES.values() if r["Type"] == "AWS::Lambda::Permission"]
        self.assertEqual(len(permissions), 1)
        properties = permissions[0]["Properties"]
        self.assertEqual(properties["Principal"], "bedrock.amazonaws.com")
        self.assertEqual(properties["SourceArn"], {"!GetAtt": "InquiryAgent.AgentArn"})
        self.assertEqual(properties["SourceAccount"], {"!Ref": "AWS::AccountId"})

    def test_function_definition(self):
        properties = RESOURCES["ActionFunction"]["Properties"]
        self.assertEqual(properties["Runtime"], "python3.13")
        self.assertTrue((LAB / properties["Code"] / "app.py").is_file())
        self.assertEqual(properties["Handler"], "app.handler")
        self.assertEqual(set(properties["Environment"]["Variables"]), {"ITEMS_TABLE", "REQUESTS_TABLE"})

    def test_no_deprecated_runtime(self):
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


class InvokeAgentTest(unittest.TestCase):
    def test_trace_summary(self):
        call = {
            "verb": "post", "apiPath": "/requests",
            "requestBody": {"content": {"application/json": [{"name": "itemId", "value": "MON-27"}]}},
        }
        for trace, expected in (
            ({"orchestrationTrace": {"invocationInput": {"actionGroupInvocationInput": call}}},
             ['[呼び出し] POST /requests {"itemId": "MON-27"}']),
            ({"orchestrationTrace": {"observation": {"actionGroupInvocationOutput": {"text": "{}"}}}},
             ["[結果] {}"]),
            ({"orchestrationTrace": {"modelInvocationOutput": {
                "metadata": {"usage": {"inputTokens": 10, "outputTokens": 2}}}}},
             ["[モデル] 入力 10・出力 2 トークン"]),
            ({"failureTrace": {"failureReason": "timeout"}}, ["[失敗] timeout"]),
            ({"preProcessingTrace": {}}, []),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(invoke_agent.summarize(trace), expected)


class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.readme = read(LAB / "README.md")
        self.cleanup = check_cleanup_steps.cleanup_section(self.readme)

    def test_cleanup_covers_all_resources(self):
        for logical_id in RESOURCES:
            with self.subTest(logical_id):
                self.assertIn(f"`{logical_id}`", self.cleanup)
        for command in (
            'aws cloudformation delete-stack --stack-name "$STACK_NAME"',
            'aws s3 rb "s3://$ARTIFACT_BUCKET" --force',
            'aws logs delete-log-group --log-group-name "/aws/lambda/$STACK_NAME-actions"',
            'aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$STACK_NAME"',
            'aws cloudformation describe-stacks --stack-name "$STACK_NAME"',
        ):
            with self.subTest(command):
                self.assertIn(command, self.cleanup)

    def test_names_in_steps_match_template(self):
        stack_name = re.search(r"^export STACK_NAME=(\S+)$", self.readme, re.M)[1]
        seed = read(LAB / "seed/items.json")
        self.assertEqual(list(json.loads(seed)), [f"{stack_name}-items"])
        # 手順の sed が、どのスタック名でもテンプレートのテーブル名に置き換えるか
        (old, new), = re.findall(r'\$\(sed "s/([^/]+)/([^/]+)/" seed/items\.json\)', self.readme)
        replaced = json.loads(seed.replace(old, new.replace("$STACK_NAME", "my-stack")))
        table_name = RESOURCES["ItemsTable"]["Properties"]["TableName"]["!Sub"]
        self.assertEqual(list(replaced), [table_name.replace("${AWS::StackName}", "my-stack")])
        used = set(re.findall(r"OutputKey=='(\w+)'", self.readme))
        self.assertTrue(used)
        self.assertLessEqual(used, set(TEMPLATE["Outputs"]))

    def test_verification_steps_run_from_repository_root(self):
        section = self.readme.split("\n## 検証\n")[1].split("\n## ")[0]
        commands = re.search(r"```bash\n(.*?)```", section, re.S)[1].splitlines()
        self.assertEqual(commands[0], 'cd "$(git rev-parse --show-toplevel)"')
        self.assertIn("pip install -r scripts/requirements.txt", commands)
        self.assertTrue((REPO_ROOT / "scripts/requirements.txt").is_file())

    def test_no_placeholders(self):
        for path in LAB.rglob("*"):
            if ".venv" in path.parts:  # 手順で作る仮想環境。Git の管理外
                continue
            if path.suffix in {".md", ".yaml", ".py", ".json", ".drawio"}:
                with self.subTest(str(path.relative_to(LAB))):
                    self.assertNotRegex(read(path), r"TODO|FIXME|TBD|未記入")

    def test_relative_links_and_anchors(self):
        for readme in (LAB / "README.md", LAB.parent / "README.md", REPO_ROOT / "README.md"):
            for link in re.findall(r"\]\(([^)#\s]+)", read(readme)):
                if "://" not in link:
                    with self.subTest(readme=str(readme), link=link):
                        self.assertTrue((readme.parent / link).exists())
        headings = set(re.findall(r"^#+ (.+)$", self.readme, re.M))
        self.assertLessEqual(set(re.findall(r"\]\(#([^)]+)\)", self.readme)), headings)

    def test_catalog_entry(self):
        rows = [r for r in read(REPO_ROOT / "README.md").splitlines() if r.startswith("|") and LAB_LINK in r]
        self.assertEqual(len(rows), 1)
        self.assertIn("**低額**", rows[0])
        if not (LAB / "architecture.png").exists():
            self.assertIn("`.drawio` のみ", rows[0])
            self.assertIn("```mermaid", self.readme)

    def test_diagram_edges_refer_to_existing_cells(self):
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            for key in ("parent", "source", "target"):
                if cell.get(key) is not None:
                    self.assertIn(cell.get(key), ids)
            if cell.get("edge") == "1":  # 矢印は、ラベルではなくアイコンや枠につなぐ
                for key in ("source", "target"):
                    self.assertFalse(cell.get(key).endswith("-label"), cell.get("id"))


if __name__ == "__main__":
    unittest.main()
