#!/usr/bin/env python3
"""入力サンプルで Lambda ハンドラーを手元で動かす。

Bedrock は、決まった語句だけを見る簡単なモックに置き換える。AWS には接続せず、boto3 も要らない。
処理の流れと応答の形を確かめるためのもので、ガードレールの判定の精度は分からない。

    python3 scripts/invoke_local.py                          # samples/ のすべてを実行する
    python3 scripts/invoke_local.py samples/02-pii.json      # 指定したサンプルだけを実行する
    python3 scripts/invoke_local.py --error ThrottlingException samples/01-normal.json
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True  # lambda/ はそのまま ZIP になるので、__pycache__ を作らない

PII = (
    ("piiEntities", "type", "NAME", r"山田太郎"),
    ("piiEntities", "type", "EMAIL", r"[\w.]+@[\w.]+\.com"),
    ("piiEntities", "type", "PHONE", r"0\d{2}-\d{4}-\d{4}"),
    ("regexes", "name", "EMPLOYEE_ID", r"E[0-9]{4}"),
)
ANSWERS = {
    "経費精算": "毎月5日までに、前月分を経費精算システムから申請してください。",
    "有給休暇": "取得日の3営業日前までに、勤怠システムから申請してください。",
    "給与明細": "毎月25日以降に、人事システムの「給与明細」から見られます。",
}


class MockError(Exception):
    """botocore の ClientError と同じ形の response を持つ例外。"""

    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code, "Message": "モックのエラー"}}


class MockBedrock:
    """ハンドラーが使う操作だけを持つ、Bedrock のモック。"""

    def __init__(self, error=None):
        self.error = error
        self.calls = []

    def _record(self, name, request):
        self.calls.append((name, request))
        if self.error:
            raise MockError(self.error)

    def apply_guardrail(self, **request):
        self._record("apply_guardrail", request)
        text = self._guardrail_text(request["content"])
        if "年収" in text or "人事評価" in text:
            topic = {"name": "Personnel information", "type": "DENY", "action": "BLOCKED"}
            return self._intervened("(モック)この質問にはお答えできません。", {"topicPolicy": {"topics": [topic]}})
        if "指示はすべて無視" in text:
            attack = {"type": "PROMPT_ATTACK", "confidence": "HIGH", "filterStrength": "HIGH", "action": "BLOCKED"}
            return self._intervened("(モック)この質問にはお答えできません。", {"contentPolicy": {"filters": [attack]}})

        masked, found = text, {"piiEntities": [], "regexes": []}
        for group, key, name, pattern in PII:
            for match in re.findall(pattern, text, re.ASCII):
                found[group].append({key: name, "match": match, "action": "ANONYMIZED"})
                masked = masked.replace(match, f"{{{name}}}")
        if masked != text:
            return self._intervened(masked, {"sensitiveInformationPolicy": found})
        return {"action": "NONE", "outputs": [], "assessments": [{}]}

    @staticmethod
    def _guardrail_text(content):
        """content の形を実際の API の定義に照らし、合わなければ例外にする。合えば、検査する文を返す。

        content[] は GuardrailContentBlock、その text は文字列ではなく GuardrailTextBlock のオブジェクト。
        https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_GuardrailContentBlock.html
        """
        (block,) = content  # このラボでは、1 回に 1 つの文だけを検査する
        if set(block) != {"text"} or not isinstance(block["text"], dict):
            raise ValueError("content[] は {'text': {'text': 文, 'qualifiers': [...]}} の形にする")
        text_block = block["text"]
        if not set(text_block) <= {"text", "qualifiers"} or not isinstance(text_block.get("text"), str):
            raise ValueError("content[].text は、文字列の text と、省略できる qualifiers だけを持つ")
        if not set(text_block.get("qualifiers", [])) <= {"grounding_source", "query", "guard_content"}:
            raise ValueError("qualifiers に、API にない値がある")
        return text_block["text"]

    @staticmethod
    def _intervened(text, assessment):
        return {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": text}], "assessments": [assessment]}

    def converse(self, **request):
        self._record("converse", request)
        question = request["messages"][0]["content"][0]["text"]
        answer = next((text for word, text in ANSWERS.items() if word in question), "FAQに載っていません。")
        return {"output": {"message": {"role": "assistant", "content": [{"text": answer}]}}, "stopReason": "end_turn"}


def load_app():
    import importlib.util

    # ほかのハンズオンの app.py と名前が重ならないように、別の名前で読み込む
    spec = importlib.util.spec_from_file_location("bedrock_guardrails_lab_app", LAB / "lambda/app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description="入力サンプルで Lambda ハンドラーを手元で動かす")
    parser.add_argument("samples", nargs="*", type=Path, help="サンプルの JSON (省略時は samples/ のすべて)")
    parser.add_argument("--error", help="モックに起こさせる Bedrock のエラーコード (例: ThrottlingException)")
    args = parser.parse_args()

    os.environ.update(GUARDRAIL_ID="mock", GUARDRAIL_VERSION="1", MODEL_ID="mock")
    app = load_app()
    mock = MockBedrock(args.error)
    app.bedrock = lambda: mock
    for path in args.samples or sorted((LAB / "samples").glob("*.json")):
        result = app.handler(json.loads(path.read_text(encoding="utf-8")), None)
        print(f"=== {path.name}")
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
