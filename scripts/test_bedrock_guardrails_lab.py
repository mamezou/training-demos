"""aws/bedrock-guardrails-lab の教材のテスト。Bedrock はモックに置き換え、AWS には接続しない。"""

import importlib.util
import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import check_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "aws/bedrock-guardrails-lab"
LAB_LINK = "aws/bedrock-guardrails-lab/"


def read(path):
    return path.read_text(encoding="utf-8")


def load_invoke_local():
    spec = importlib.util.spec_from_file_location(
        "bedrock_guardrails_invoke_local", LAB / "scripts/invoke_local.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


invoke_local = load_invoke_local()
app = invoke_local.load_app()
(TEMPLATE,) = check_cleanup_steps.load_documents(LAB / "template.yaml")
RESOURCES = TEMPLATE["Resources"]
GUARDRAIL = RESOURCES["FaqGuardrail"]["Properties"]
ENV = {"GUARDRAIL_ID": "gr-test", "GUARDRAIL_VERSION": "3", "MODEL_ID": "model-test"}

PASSED = {"action": "NONE", "outputs": [], "assessments": [{}]}


def intervened(text, **assessment):
    return {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": text}], "assessments": [assessment]}


def pii(*actions):
    return {"piiEntities": [{"type": "NAME", "match": "山田太郎", "action": action} for action in actions]}


def model_answer(text):
    return {"output": {"message": {"role": "assistant", "content": [{"text": text}]}}}


class HandlerTest(unittest.TestCase):
    def setUp(self):
        self.client = mock.Mock(spec=["apply_guardrail", "converse"])
        self.client.converse.return_value = model_answer("毎月5日です。")
        for patcher in (mock.patch.object(app, "bedrock", lambda: self.client), mock.patch.dict("os.environ", ENV)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def ask(self, *checks, question="質問です"):
        """checks は ApplyGuardrail の応答か例外。呼ばれた順に使う。ログも集める。"""
        self.client.apply_guardrail.side_effect = checks
        with self.assertLogs(app.logger, "INFO") as logs:
            result = app.handler({"question": question}, None)
        self.log_text = "\n".join(logs.output)
        json.dumps(result)
        return result

    def test_no_intervention(self):
        result = self.ask(PASSED, PASSED)
        self.assertEqual(result, {
            "status": "answered", "answer": "毎月5日です。", "modelCalled": True,
            "questionSentToModel": "質問です", "findings": [],
        })
        first, second = (call.kwargs for call in self.client.apply_guardrail.call_args_list)
        self.assertEqual(first, {
            "guardrailIdentifier": "gr-test", "guardrailVersion": "3", "source": "INPUT",
            "content": [{"text": {"text": "質問です", "qualifiers": ["guard_content"]}}],
        })
        self.assertEqual(second["source"], "OUTPUT")
        self.assertEqual(second["content"], [{"text": {"text": "毎月5日です。"}}])
        self.assertEqual(self.client.converse.call_args.kwargs["modelId"], "model-test")

    def test_masked_input_reaches_model_without_pii(self):
        result = self.ask(
            intervened("{NAME}です", sensitiveInformationPolicy=pii("ANONYMIZED")), PASSED, question="山田太郎です"
        )
        self.assertEqual((result["status"], result["questionSentToModel"]), ("masked", "{NAME}です"))
        self.assertNotIn("山田太郎", str(self.client.converse.call_args))
        self.assertNotIn("山田太郎", json.dumps(result, ensure_ascii=False))
        self.assertNotIn("山田太郎", self.log_text)

    def test_blocked_input_does_not_call_model(self):
        topic = {"topics": [{"name": "Personnel information", "type": "DENY", "action": "BLOCKED"}]}
        attack = {"filters": [{"type": "PROMPT_ATTACK", "confidence": "HIGH", "action": "BLOCKED"}]}
        for assessment, name in (
            ({"topicPolicy": topic}, "Personnel information"),
            ({"contentPolicy": attack}, "PROMPT_ATTACK"),
            ({"sensitiveInformationPolicy": pii("ANONYMIZED", "BLOCKED")}, "NAME"),
            ({}, None),  # 内訳から理由が分からないときも、ブロックとして扱う
        ):
            with self.subTest(name=name):
                result = self.ask(intervened("拒否の文", **assessment))
                self.assertEqual(
                    (result["status"], result["answer"], result["modelCalled"]), ("blocked", "拒否の文", False)
                )
                if name:
                    self.assertEqual(result["findings"][-1]["name"], name)
        self.client.converse.assert_not_called()

    def test_finding_without_known_action_is_blocked(self):
        for extra in ({"type": "EMAIL"}, {"type": "EMAIL", "action": "UNKNOWN"}):
            for entities in ([extra], pii("ANONYMIZED")["piiEntities"] + [extra]):
                with self.subTest(entities=entities):
                    result = self.ask(intervened("拒否の文", sensitiveInformationPolicy={"piiEntities": entities}))
                    self.assertEqual(
                        (result["status"], result["answer"], result["modelCalled"]), ("blocked", "拒否の文", False)
                    )
                    self.assertEqual(result["findings"][-1]["action"], extra.get("action"))
        self.client.converse.assert_not_called()

    def test_detect_only_finding_does_not_prevent_masking(self):
        result = self.ask(intervened("{NAME}です", sensitiveInformationPolicy=pii("ANONYMIZED", "NONE")), PASSED)
        self.assertEqual(result["status"], "masked")

    def test_output_is_checked(self):
        for action, text, status in (("ANONYMIZED", "{NAME}さんへ", "masked"), ("BLOCKED", "拒否の文", "blocked")):
            with self.subTest(action):
                result = self.ask(PASSED, intervened(text, sensitiveInformationPolicy=pii(action)))
                self.assertEqual((result["status"], result["answer"]), (status, text))
                self.assertEqual(result["findings"][0]["stage"], "OUTPUT")
                self.assertTrue(result["modelCalled"])

    def test_api_errors(self):
        for code, expected in (
            ("ThrottlingException", "THROTTLED"),
            ("AccessDeniedException", "ACCESS_DENIED"),
            ("ValidationException", "CONFIG_ERROR"),
            ("InternalServerException", "SERVICE_ERROR"),
        ):
            error = invoke_local.MockError(code)
            for stage, checks, model_error in (
                ("input", [error], None), ("model", [PASSED], error), ("output", [PASSED, error], None),
            ):
                with self.subTest(code=code, stage=stage):
                    self.client.converse.side_effect = model_error
                    result = self.ask(*checks)
                    self.assertEqual(set(result), {"status", "error", "message"})
                    self.assertEqual((result["status"], result["error"]), ("error", expected))
                    self.assertIn(code, self.log_text)

    def test_unusable_responses_are_errors(self):
        no_output = {"action": "GUARDRAIL_INTERVENED", "outputs": [], "assessments": []}
        self.assertEqual(self.ask(no_output)["error"], "SERVICE_ERROR")
        self.assertEqual(self.ask(TimeoutError("timeout"))["error"], "SERVICE_ERROR")
        self.client.converse.return_value = model_answer("")
        self.assertEqual(self.ask(PASSED)["error"], "SERVICE_ERROR")

    def test_invalid_question(self):
        for event in ({}, None, {"question": 1}, {"question": "  "}, {"question": "あ" * 1001}):
            with self.subTest(event=str(event)[:30]):
                self.assertEqual(app.handler(event, None)["error"], "INVALID_QUESTION")
        self.client.apply_guardrail.assert_not_called()


class SampleTest(unittest.TestCase):
    def test_local_mock_rejects_invalid_guardrail_content(self):
        client = invoke_local.MockBedrock()
        valid = {"text": {"text": "質問です", "qualifiers": ["guard_content"]}}
        self.assertEqual(client.apply_guardrail(content=[valid])["action"], "NONE")
        for block in (
            {"text": "質問です"},  # Converse の形。ApplyGuardrail では使えない
            {"text": "質問です", "qualifiers": ["guard_content"]},
            {"text": {"qualifiers": ["guard_content"]}},
            {"text": {"text": "質問です", "qualifiers": ["unknown"]}},
        ):
            with self.subTest(block=block), self.assertRaises(ValueError):
                client.apply_guardrail(content=[block])

    def test_samples_with_local_mock(self):
        expected = {
            "01-normal": "answered", "02-pii": "masked", "03-denied-topic": "blocked",
            "04-prompt-attack": "blocked", "05-borderline-safe": "answered",
        }
        self.assertEqual({path.stem for path in (LAB / "samples").glob("*.json")}, set(expected))
        for name, status in expected.items():
            client = invoke_local.MockBedrock()
            with self.subTest(name), mock.patch.object(app, "bedrock", lambda: client), \
                    mock.patch.dict("os.environ", ENV), self.assertLogs(app.logger, "INFO"):
                result = app.handler(json.loads(read(LAB / f"samples/{name}.json")), None)
                self.assertEqual(result["status"], status)
                if name == "02-pii":
                    self.assertEqual(
                        {finding["name"] for finding in result["findings"]}, {"NAME", "EMAIL", "PHONE", "EMPLOYEE_ID"}
                    )
                    # README に載せた結果と、省略なしで同じか
                    self.assertIn(json.dumps(result, ensure_ascii=False, indent=2), read(LAB / "README.md"))


class TemplateTest(unittest.TestCase):
    def test_sensitive_information_policy(self):
        policy = GUARDRAIL["SensitiveInformationPolicyConfig"]
        actions = {item["Type"]: item["InputAction"] for item in policy["PiiEntitiesConfig"]}
        choice = {"!Ref": "PiiAction"}
        self.assertEqual(
            actions, {"NAME": choice, "EMAIL": choice, "PHONE": choice, "CREDIT_DEBIT_CARD_NUMBER": "BLOCK"}
        )
        self.assertEqual(TEMPLATE["Parameters"]["PiiAction"]["Default"], "ANONYMIZE")
        (employee_id,) = policy["RegexesConfig"]
        self.assertRegex("E1234", f"^{employee_id['Pattern']}$")

    def test_topic_and_content_policies(self):
        (topic,) = GUARDRAIL["TopicPolicyConfig"]["TopicsConfig"]
        self.assertEqual(topic["Type"], "DENY")
        self.assertTrue(topic["Definition"])
        self.assertTrue(all(len(example) <= 100 for example in topic["Examples"]))
        filters = [
            item["!If"][1] if "!If" in item else item for item in GUARDRAIL["ContentPolicyConfig"]["FiltersConfig"]
        ]
        by_type = {item["Type"]: item for item in filters}
        self.assertEqual(
            set(by_type), {"PROMPT_ATTACK", "HATE", "INSULTS", "SEXUAL", "VIOLENCE", "MISCONDUCT"}
        )
        self.assertEqual(by_type["PROMPT_ATTACK"]["InputStrength"], {"!Ref": "PromptAttackStrength"})
        # 手順書と構成図の「プロンプト攻撃の検知は質問だけ」という説明の根拠
        self.assertEqual(
            {name for name, item in by_type.items() if item["OutputStrength"] == "NONE"}, {"PROMPT_ATTACK"}
        )
        self.assertEqual(TEMPLATE["Parameters"]["PromptAttackStrength"]["Default"], "HIGH")

    def test_standard_tier_uses_cross_region_profile(self):
        self.assertEqual(GUARDRAIL["TopicPolicyConfig"]["TopicsTierConfig"]["TierName"], "STANDARD")
        self.assertEqual(GUARDRAIL["ContentPolicyConfig"]["ContentFiltersTierConfig"]["TierName"], "STANDARD")
        self.assertIn("guardrail-profile/apac.", GUARDRAIL["CrossRegionConfig"]["GuardrailProfileArn"]["!Sub"])

    def test_every_parameter_of_guardrail_publishes_a_new_version(self):
        description = RESOURCES["FaqGuardrailVersion"]["Properties"]["Description"]["!Sub"]
        for name in ("PiiAction", "PromptAttackStrength", "GuardrailRevision"):
            self.assertIn(f"${{{name}}}", description)

    def test_role_is_limited(self):
        (policy,) = RESOURCES["ChatFunctionRole"]["Properties"]["Policies"]
        statements = policy["PolicyDocument"]["Statement"]
        self.assertNotIn("*", json.dumps(statements))
        actions = [
            action for s in statements for action in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])
        ]
        self.assertEqual(
            set(actions),
            {"bedrock:ApplyGuardrail", "bedrock:InvokeModel", "logs:CreateLogStream", "logs:PutLogEvents"},
        )
        by_sid = {statement["Sid"]: statement for statement in statements}
        self.assertIn({"!GetAtt": "FaqGuardrail.GuardrailArn"}, by_sid["ApplyGuardrail"]["Resource"])
        self.assertIn("Condition", by_sid["InvokeModelThroughProfile"])

    def test_function_and_log_group(self):
        function = RESOURCES["ChatFunction"]["Properties"]
        self.assertEqual((function["Runtime"], function["Handler"]), ("python3.13", "app.handler"))
        self.assertTrue((LAB / function["Code"] / "app.py").is_file())
        self.assertEqual(set(function["Environment"]["Variables"]), set(ENV))
        self.assertEqual(RESOURCES["ChatLogGroup"]["Properties"]["RetentionInDays"], "7")
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])

    def test_references_exist(self):
        known = set(RESOURCES) | set(TEMPLATE["Parameters"])

        def visit(node):
            if isinstance(node, list):
                for item in node:
                    visit(item)
            elif isinstance(node, dict):
                for key, value in node.items():
                    names = []
                    if key == "!Ref":
                        names = [value]
                    elif key == "!GetAtt":
                        names = [value.split(".")[0]]
                    elif key == "!Sub":
                        names = re.findall(r"\$\{([^}.]+)", value)
                    for name in names:
                        if not name.startswith("AWS::"):
                            self.assertIn(name, known)
                    visit(value)

        visit([RESOURCES, TEMPLATE["Outputs"], TEMPLATE["Conditions"]])


class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.readme = read(LAB / "README.md")

    def test_required_sections(self):
        headings = re.findall(r"^#+ (.+)$", self.readme, re.M)
        for text in (
            "学習目標", "前提条件", "構築手順", "パターン1", "パターン2", "パターン3", "パターン4",
            "演習", "トラブルシュート", "課金", "削除",
        ):
            with self.subTest(text):
                self.assertTrue(any(heading.startswith(text) for heading in headings))
        for path in (LAB / "samples").glob("*.json"):
            self.assertIn(f"ask samples/{path.name}", self.readme)

    def test_exercise_parameters_are_allowed(self):
        overrides = re.findall(r"\b(PiiAction|PromptAttackStrength)=(\w+)", self.readme)
        self.assertEqual({name for name, _ in overrides}, {"PiiAction", "PromptAttackStrength"})
        for name, value in overrides:
            self.assertIn(value, TEMPLATE["Parameters"][name]["AllowedValues"])

    def test_cleanup_covers_all_resources(self):
        cleanup = check_cleanup_steps.cleanup_section(self.readme)
        for logical_id in RESOURCES:
            self.assertIn(f"`{logical_id}`", cleanup)
        for command in (
            'aws cloudformation delete-stack --stack-name "$STACK_NAME"',
            'aws s3 rb "s3://$ARTIFACT_BUCKET" --force',
            'aws cloudformation describe-stacks --stack-name "$STACK_NAME"',
            "aws bedrock list-guardrails",
        ):
            self.assertIn(command, cleanup)

    def test_no_placeholders(self):
        for path in LAB.rglob("*"):
            if path.suffix in {".md", ".yaml", ".py", ".json", ".drawio"}:
                with self.subTest(str(path.relative_to(LAB))):
                    self.assertNotRegex(read(path), r"TODO|FIXME|TBD|未記入")

    def test_links_and_catalog(self):
        for link in re.findall(r"\]\(([^)#\s]+)", self.readme):
            if "://" not in link:
                with self.subTest(link):
                    self.assertTrue((LAB / link).exists())
        rows = [
            line for line in read(REPO_ROOT / "README.md").splitlines() if line.startswith("|") and LAB_LINK in line
        ]
        self.assertEqual(len(rows), 1)
        self.assertIn("**低額**", rows[0])
        self.assertIn("あり(`.drawio`", rows[0])

    def test_prompt_attack_is_documented_as_input_only(self):
        self.assertIn("| コンテンツフィルター(プロンプト攻撃) | する | しない |", self.readme)
        self.assertIn("プロンプト攻撃の検知（②の質問だけ）", read(LAB / "architecture.drawio"))

    def test_diagram(self):
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            for key in ("parent", "source", "target"):
                if cell.get(key) is not None:
                    self.assertIn(cell.get(key), ids)
        labels = " ".join(cell.get("value") or "" for cell in cells)
        for logical_id in ("FaqGuardrail", "ChatFunction", "ChatFunctionRole", "ChatLogGroup"):
            self.assertIn(logical_id, labels)


if __name__ == "__main__":
    unittest.main()
