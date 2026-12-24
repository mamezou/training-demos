#!/bin/sh
# VM の中で、Blob の名前解決と読み書きを確かめる。az vm run-command invoke から実行する。
# 引数: Storage Account の名前
# 認証には VM のマネージド ID を使う。トークンは画面に出さない。
set -u

ACCOUNT="${1:?Storage Account の名前を指定してください}"
BLOB_HOST="${ACCOUNT}.blob.core.windows.net"
BLOB_URL="https://${BLOB_HOST}/lab/hello.txt"
API_VERSION="2023-11-03"
BODY_FILE=$(mktemp)
trap 'rm -f "$BODY_FILE"' EXIT

# 直前の名前解決の結果を使わないように、OS のキャッシュを消す
resolvectl flush-caches 2>/dev/null || true

IP=$(getent ahostsv4 "$BLOB_HOST" | awk 'NR == 1 { print $1 }')
case "$IP" in
  "") echo "名前解決: 失敗 ($BLOB_HOST)"; exit 0 ;;
  10.10.*) echo "名前解決: $IP (プライベート IP)" ;;
  *) echo "名前解決: $IP (パブリック IP)" ;;
esac

TOKEN=$(curl -s -m 10 -H "Metadata: true" \
  "http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https%3A%2F%2Fstorage.azure.com%2F" |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])' 2>/dev/null)
if [ -z "$TOKEN" ]; then
  echo "マネージド ID のトークンを取得できませんでした"
  exit 0
fi

# 失敗したときは、応答の XML からエラーコードを取り出して添える
report() {
  error=$(sed -n 's/.*<Code>\([^<]*\)<\/Code>.*/\1/p' "$BODY_FILE")
  echo "$1: HTTP $2 $error"
}

STATUS=$(curl -s -m 20 -o "$BODY_FILE" -w '%{http_code}' -X PUT \
  -H "Authorization: Bearer $TOKEN" \
  -H "x-ms-version: $API_VERSION" \
  -H "x-ms-blob-type: BlockBlob" \
  -H "Content-Type: text/plain" \
  --data "hello from $(hostname)" "$BLOB_URL")
report "書き込み" "$STATUS"

STATUS=$(curl -s -m 20 -o "$BODY_FILE" -w '%{http_code}' \
  -H "Authorization: Bearer $TOKEN" \
  -H "x-ms-version: $API_VERSION" "$BLOB_URL")
report "読み取り" "$STATUS"
if [ "$STATUS" = "200" ]; then
  echo "内容: $(cat "$BODY_FILE")"
fi
