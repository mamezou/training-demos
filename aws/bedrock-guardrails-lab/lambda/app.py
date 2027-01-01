"""社内FAQチャットの Lambda 関数。入力と応答を Amazon Bedrock Guardrails で検査する。

1. ApplyGuardrail (INPUT) で質問を検査する。ブロックなら、モデルを呼ばずに終える
2. Converse でモデルを呼ぶ。個人情報があれば、マスクした後の質問だけを渡す
3. ApplyGuardrail (OUTPUT) で回答を検査してから返す

検査に失敗したときは、検査していない文を返さずにエラーにする。
"""

import functools
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# ガードレールの料金の 1 テキスト単位 (1,000 文字) に収める
MAX_QUESTION_LENGTH = 1000

SYSTEM_PROMPT = """あなたは社内FAQの担当者です。次のFAQだけをもとに、日本語で簡潔に答えてください。
FAQにない質問には「FAQに載っていないため、社内ポータルの問い合わせ窓口に確認してください」と答えてください。
{NAME} や {EMAIL} のような表記は、個人情報を伏せた跡です。元の値を推測しないでください。

# FAQ
- 経費精算の締め切り: 毎月5日。前月分を経費精算システムから申請する
- 有給休暇の申請: 取得日の3営業日前までに、勤怠システムから申請する
- パスワードの再設定: 社内ポータルの「パスワードを忘れた場合」から行う
- 自分の給与明細の見方: 毎月25日以降に、人事システムの「給与明細」から見る
"""

# Bedrock のエラーコードと、利用者に返すエラーの対応
ERRORS = {
    "ThrottlingException": ("THROTTLED", "混み合っています。少し待ってからやり直してください。"),
    "ServiceQuotaExceededException": ("THROTTLED", "混み合っています。少し待ってからやり直してください。"),
    "AccessDeniedException": ("ACCESS_DENIED", "Bedrock を呼び出す権限がありません。管理者に連絡してください。"),
    "ResourceNotFoundException": ("CONFIG_ERROR", "Bedrock の設定に誤りがあります。管理者に連絡してください。"),
    "ValidationException": ("CONFIG_ERROR", "Bedrock の設定に誤りがあります。管理者に連絡してください。"),
}
DEFAULT_ERROR = ("SERVICE_ERROR", "回答を作れませんでした。時間をおいてやり直してください。")


@functools.lru_cache(maxsize=None)
def bedrock():
    """Bedrock のクライアントを返す。ローカル実行とテストでは、この関数をモックに差し替える。"""
    import boto3  # モックで動かすときに boto3 がなくても済むように、ここで読み込む
    from botocore.config import Config

    # 3 回の呼び出しが、関数のタイムアウト (60 秒) に収まるようにする
    config = Config(connect_timeout=2, read_timeout=7, retries={"total_max_attempts": 2})
    return boto3.client("bedrock-runtime", config=config)


def summarize(stage, assessments):
    """検査の内訳。検出した元の値 (match) は個人情報を含むので、取り出さない。"""
    findings = []
    for assessment in assessments:
        topics = assessment.get("topicPolicy", {}).get("topics", [])
        filters = assessment.get("contentPolicy", {}).get("filters", [])
        sensitive = assessment.get("sensitiveInformationPolicy", {})
        for policy, items, key in (
            ("禁止トピック", topics, "name"),
            ("コンテンツフィルター", filters, "type"),
            ("個人情報", sensitive.get("piiEntities", []), "type"),
            ("個人情報(正規表現)", sensitive.get("regexes", []), "name"),
        ):
            for item in items:
                findings.append(
                    {"stage": stage, "policy": policy, "name": item.get(key), "action": item.get("action")}
                )
    return findings


def check(stage, text):
    """ガードレールで検査し、(結果, 使ってよい文, 内訳) を返す。結果は passed・masked・blocked。"""
    # Converse と違い、content[].text は文字列ではなく、text と qualifiers を持つオブジェクト (GuardrailTextBlock)
    # https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_GuardrailContentBlock.html
    text_block = {"text": text}
    # プロンプト攻撃の検知は入力だけが対象。回答 (OUTPUT) は、個人情報・禁止トピック・有害な内容だけを検査する
    if stage == "INPUT":
        text_block["qualifiers"] = ["guard_content"]  # 利用者の入力として、プロンプト攻撃も検査する
    response = bedrock().apply_guardrail(
        guardrailIdentifier=os.environ["GUARDRAIL_ID"],
        guardrailVersion=os.environ["GUARDRAIL_VERSION"],
        source=stage,
        content=[{"text": text_block}],
    )
    findings = summarize(stage, response.get("assessments", []))
    if response["action"] == "NONE":
        return "passed", text, findings

    output = "".join(item["text"] for item in response.get("outputs", []))
    if not output:
        raise RuntimeError("guardrail intervened without output")
    # action は、マスクでもブロックでも GUARDRAIL_INTERVENED になる。内訳の action で見分け、
    # マスクだけだと確かめられないときは、ブロックとして扱う
    actions = {finding["action"] for finding in findings}
    masked = "ANONYMIZED" in actions and actions <= {"ANONYMIZED", "NONE"}
    return ("masked" if masked else "blocked"), output, findings


def ask_model(question):
    response = bedrock().converse(
        modelId=os.environ["MODEL_ID"],
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": question}]}],
        inferenceConfig={"maxTokens": 500, "temperature": 0},
    )
    answer = "".join(block.get("text", "") for block in response["output"]["message"]["content"])
    if not answer.strip():
        raise RuntimeError("model returned no text")
    return answer


def chat(question):
    input_result, safe_question, findings = check("INPUT", question)
    if input_result == "blocked":
        return {"status": "blocked", "answer": safe_question, "modelCalled": False, "findings": findings}

    output_result, answer, output_findings = check("OUTPUT", ask_model(safe_question))
    if output_result == "blocked":
        status = "blocked"
    else:
        status = "masked" if "masked" in (input_result, output_result) else "answered"
    return {
        "status": status,
        "answer": answer,
        "modelCalled": True,
        "questionSentToModel": safe_question,
        "findings": findings + output_findings,
    }


def error_result(code, message):
    return {"status": "error", "error": code, "message": message}


def handler(event, _context):
    question = event.get("question") if isinstance(event, dict) else None
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= MAX_QUESTION_LENGTH:
        return error_result("INVALID_QUESTION", f"question は 1 から {MAX_QUESTION_LENGTH} 文字にしてください。")

    try:
        result = chat(question.strip())
    except Exception as error:
        # botocore の ClientError は response を持つ。タイムアウトなど、ほかの例外は持たない
        detail = (getattr(error, "response", None) or {}).get("Error", {})
        logger.error(json.dumps(
            {"exception": type(error).__name__, "code": detail.get("Code"), "message": detail.get("Message")},
            ensure_ascii=False,
        ))
        result = error_result(*ERRORS.get(detail.get("Code"), DEFAULT_ERROR))

    # 質問と回答の本文は記録しない
    logger.info(json.dumps(
        {"status": result["status"], "error": result.get("error"), "findings": result.get("findings", [])},
        ensure_ascii=False,
    ))
    return result
