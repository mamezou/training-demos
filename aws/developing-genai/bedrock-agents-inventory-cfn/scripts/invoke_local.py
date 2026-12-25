#!/usr/bin/env python3
"""サンプルイベントで Lambda ハンドラーを手元で動かす。

DynamoDB は seed/items.json を読み込んだスタブに置き換える。AWS には接続せず、boto3 も要らない。

    python3 scripts/invoke_local.py                             # events/ のすべてを実行する
    python3 scripts/invoke_local.py events/create-request.json  # 指定したイベントだけを実行する
"""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True  # lambda/ はそのまま ZIP になるので、__pycache__ を作らない
sys.path.insert(0, str(LAB / "lambda"))

import app  # noqa: E402  (lambda/ を検索パスに加えた後に読み込む)


class StubTable:
    """ハンドラーが使う操作だけを持つ、メモリ上のテーブル。"""

    def __init__(self, key, records=()):
        self.key = key
        self.records = {record[key]: record for record in records}

    def get_item(self, Key):
        record = self.records.get(Key[self.key])
        return {"Item": record} if record else {}

    def scan(self):
        return {"Items": list(self.records.values())}

    def put_item(self, Item, ConditionExpression):
        if ConditionExpression != f"attribute_not_exists({self.key})":
            raise ValueError(f"スタブが対応していない条件: {ConditionExpression}")
        if Item[self.key] in self.records:
            raise RuntimeError("ConditionalCheckFailedException")
        self.records[Item[self.key]] = Item


def load_seed():
    """batch-write-item の形式を、boto3 のリソース API が返す形に変える。"""
    (requests,) = json.loads((LAB / "seed/items.json").read_text(encoding="utf-8")).values()
    convert = {"S": str, "N": Decimal}
    return [
        {
            name: convert[kind](value)
            for name, typed in request["PutRequest"]["Item"].items()
            for kind, value in typed.items()
        }
        for request in requests
    ]


def use_stub_tables():
    """ハンドラーのテーブルをスタブに差し替え、そのスタブを返す。"""
    tables = {
        "ITEMS_TABLE": StubTable("itemId", load_seed()),
        "REQUESTS_TABLE": StubTable("requestId"),
    }
    app.table = tables.__getitem__
    return tables


def main():
    parser = argparse.ArgumentParser(description="サンプルイベントで Lambda ハンドラーを手元で動かす")
    parser.add_argument("events", nargs="*", type=Path, help="イベントの JSON (省略時は events/ のすべて)")
    args = parser.parse_args()

    tables = use_stub_tables()
    for path in args.events or sorted((LAB / "events").glob("*.json")):
        response = app.handler(json.loads(path.read_text(encoding="utf-8")), None)
        body = json.loads(response["response"]["responseBody"]["application/json"]["body"])
        print(f"=== {path.name}")
        print("Lambda の応答:", json.dumps(response, ensure_ascii=False, indent=2))
        print("body の中身:", json.dumps(body, ensure_ascii=False, indent=2))
    print(f"=== スタブに登録された申請: {len(tables['REQUESTS_TABLE'].records)} 件")


if __name__ == "__main__":
    main()
