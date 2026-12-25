"""備品の在庫照会と申請登録を行う、Bedrock Agents のアクショングループ用 Lambda 関数。

openapi.yaml の operation と ROUTES が 1 対 1 で対応する。operation を増やすときは両方を直す。
"""

import functools
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MAX_QUANTITY = 10
MAX_REASON_LENGTH = 200


class ApiError(Exception):
    """エージェントに理由を伝えるエラー。message はモデルが読み、利用者への説明に使う。"""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@functools.lru_cache(maxsize=None)
def table(env_name):
    """環境変数で指定したテーブルを返す。ローカル実行では、この関数をスタブに差し替える。"""
    import boto3  # スタブで動かすときに boto3 がなくても済むように、ここで読み込む

    return boto3.resource("dynamodb").Table(os.environ[env_name])


def to_item(record):
    # DynamoDB の数値は Decimal で返り、そのままでは JSON にできない
    return {
        "itemId": record["itemId"],
        "name": record["name"],
        "category": record["category"],
        "stock": int(record["stock"]),
        "location": record["location"],
    }


def find_item(item_id):
    if not item_id:
        raise ApiError(400, "INVALID_ITEM_ID", "itemId を指定してください。")
    record = table("ITEMS_TABLE").get_item(Key={"itemId": item_id}).get("Item")
    if record is None:
        raise ApiError(404, "ITEM_NOT_FOUND", f"備品 {item_id} は登録されていません。")
    return to_item(record)


def list_items(_params, _body):
    records, start = [], {}
    while True:
        page = table("ITEMS_TABLE").scan(**start)
        records.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        start = {"ExclusiveStartKey": page["LastEvaluatedKey"]}
    items = sorted((to_item(record) for record in records), key=lambda item: item["itemId"])
    return 200, {"items": items}


def get_item_stock(params, _body):
    return 200, find_item(params.get("itemId"))


def create_request(_params, body):
    # モデルが作った値をそのまま信用せず、登録の前に検証する
    quantity_text = str(body.get("quantity", ""))
    if not re.fullmatch(r"[0-9]{1,2}", quantity_text) or not 1 <= int(quantity_text) <= MAX_QUANTITY:
        raise ApiError(400, "INVALID_QUANTITY", f"quantity は 1 から {MAX_QUANTITY} の整数にしてください。")
    requester_id = str(body.get("requesterId", ""))
    if not re.fullmatch(r"E[0-9]{4}", requester_id):
        raise ApiError(400, "INVALID_REQUESTER_ID", "requesterId は E と 4 桁の数字 (例: E1234) にしてください。")
    reason = str(body.get("reason", "")).strip()
    if not 1 <= len(reason) <= MAX_REASON_LENGTH:
        raise ApiError(400, "INVALID_REASON", f"reason は 1 から {MAX_REASON_LENGTH} 文字にしてください。")

    quantity = int(quantity_text)
    item = find_item(body.get("itemId"))
    if item["stock"] < quantity:
        raise ApiError(
            409, "INSUFFICIENT_STOCK", f"{item['name']} の在庫は {item['stock']} 個で、{quantity} 個は申請できません。"
        )

    # 申請は承認待ちで登録する。在庫は承認後に減らす想定なので、ここでは変えない
    request = {
        "requestId": f"REQ-{uuid.uuid4().hex[:12]}",
        "itemId": item["itemId"],
        "quantity": quantity,
        "requesterId": requester_id,
        "reason": reason,
        "status": "PENDING",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    table("REQUESTS_TABLE").put_item(
        Item=request, ConditionExpression="attribute_not_exists(requestId)"
    )
    return 201, request


ROUTES = {
    ("GET", "/items"): list_items,
    ("GET", "/items/{itemId}"): get_item_stock,
    ("POST", "/requests"): create_request,
}


def read_parameters(event):
    """パスとクエリのパラメータ。値は、型にかかわらず文字列で届く。"""
    return {item["name"]: item["value"] for item in event.get("parameters") or []}


def read_body(event):
    """リクエスト本文。JSON ではなく、name・type・value の配列で届く。"""
    content = (event.get("requestBody") or {}).get("content") or {}
    properties = (content.get("application/json") or {}).get("properties") or []
    return {item["name"]: item["value"] for item in properties}


def handler(event, _context):
    method, path = event["httpMethod"], event["apiPath"]
    try:
        action = ROUTES.get((method, path))
        if action is None:
            raise ApiError(404, "UNKNOWN_OPERATION", f"{method} {path} には対応していません。")
        status, body = action(read_parameters(event), read_body(event))
    except ApiError as error:
        status, body = error.status, {"error": error.code, "message": error.message}
    except Exception:
        # 詳細はログだけに残し、モデルには渡さない
        logger.exception("unexpected error")
        status, body = 500, {"error": "INTERNAL_ERROR", "message": "処理に失敗しました。"}

    # 申請理由や社員番号は記録しない
    logger.info(json.dumps(
        {"sessionId": event.get("sessionId"), "method": method, "apiPath": path, "status": status}
    ))
    return {
        "messageVersion": "1.0",
        "response": {
            "actionGroup": event["actionGroup"],
            "apiPath": path,
            "httpMethod": method,
            "httpStatusCode": status,
            # body はオブジェクトではなく、JSON の文字列で返す
            "responseBody": {"application/json": {"body": json.dumps(body, ensure_ascii=False)}},
        },
    }
