#!/usr/bin/env python3
"""エージェントに質問を送り、回答とトレースの要点を表示する。boto3 が必要。

    python3 scripts/invoke_agent.py --session-id demo-1 "27インチのモニターの在庫は?"

エージェントとエイリアスの ID は、環境変数 AGENT_ID と AGENT_ALIAS_ID から読む。
"""

import argparse
import json
import os
import sys
import uuid


def pairs(items):
    return {item["name"]: item.get("value") for item in items or []}


def summarize(trace):
    """トレース 1 件を、表示する行の一覧に変える。"""
    if "failureTrace" in trace:
        return [f"[失敗] {trace['failureTrace'].get('failureReason')}"]
    lines = []
    step = trace.get("orchestrationTrace", {})
    if "rationale" in step:
        lines.append(f"[判断] {step['rationale'].get('text')}")
    call = step.get("invocationInput", {}).get("actionGroupInvocationInput")
    if call:
        values = pairs(call.get("parameters"))
        for properties in call.get("requestBody", {}).get("content", {}).values():
            values.update(pairs(properties))
        arguments = json.dumps(values, ensure_ascii=False)
        lines.append(f"[呼び出し] {call.get('verb', '').upper()} {call.get('apiPath')} {arguments}")
    observation = step.get("observation", {})
    if "actionGroupInvocationOutput" in observation:
        lines.append(f"[結果] {observation['actionGroupInvocationOutput'].get('text')}")
    if "repromptResponse" in observation:
        lines.append(f"[再試行] {observation['repromptResponse'].get('text')}")
    if "finalResponse" in observation:
        lines.append("[最終回答] を作成")
    usage = step.get("modelInvocationOutput", {}).get("metadata", {}).get("usage")
    if usage:
        lines.append(f"[モデル] 入力 {usage.get('inputTokens')}・出力 {usage.get('outputTokens')} トークン")
    return lines


def main():
    parser = argparse.ArgumentParser(description="エージェントに質問を送る")
    parser.add_argument("text", help="質問の文")
    parser.add_argument("--session-id", default=f"demo-{uuid.uuid4()}", help="会話を続けるときは同じ値にする")
    parser.add_argument("--trace-file", help="トレースの全文を保存する JSON ファイル")
    args = parser.parse_args()

    missing = [name for name in ("AGENT_ID", "AGENT_ALIAS_ID") if not os.environ.get(name)]
    if missing:
        sys.exit(f"環境変数を設定してください: {', '.join(missing)}")

    import boto3  # 引数と環境変数の誤りは、boto3 がなくても分かるようにする

    response = boto3.client("bedrock-agent-runtime").invoke_agent(
        agentId=os.environ["AGENT_ID"],
        agentAliasId=os.environ["AGENT_ALIAS_ID"],
        sessionId=args.session_id,
        inputText=args.text,
        enableTrace=True,
    )
    answer, traces = b"", []
    for event in response["completion"]:
        if "chunk" in event:
            answer += event["chunk"]["bytes"]
        elif "trace" in event:
            traces.append(event["trace"])
            for line in summarize(event["trace"].get("trace", {})):
                print(line)

    print(f"\n回答: {answer.decode('utf-8')}")
    print(f"セッション ID: {args.session_id}")
    if args.trace_file:
        with open(args.trace_file, "w", encoding="utf-8") as file:
            json.dump(traces, file, ensure_ascii=False, indent=2, default=str)
        print(f"トレースを保存: {args.trace_file}")


if __name__ == "__main__":
    main()
