#!/usr/bin/env bash
# デプロイした設定と、バージョニング・ユーザー委任 SAS の動作をまとめて確かめる。
# 使い方: bash verify.sh [リソースグループ名]
# documents コンテナーに確認用の Blob を 1 つ作り、終わったら削除する。SAS は画面に出さない。
set -uo pipefail

RG="${1:-rg-lab-az104-blob-protection}"
DEPLOYMENT=main
FAILED=0
WORK=$(mktemp -d)
BLOB="verify/$(date +%s)-$$.txt"
UPLOADED=0

ok() { echo "[OK] $1"; }
ng() {
  echo "[NG] $1"
  FAILED=$((FAILED + 1))
}
check() { # 説明 期待値 実際の値
  if [ "$2" = "$3" ]; then ok "$1: $3"; else ng "$1: 期待 $2 / 実際 ${3:-取得できない}"; fi
}

output() {
  az deployment group show -g "$RG" -n "$DEPLOYMENT" --query "properties.outputs.$1.value" -o tsv
}
SA=$(output storageAccountName)
DOCS=$(output documentsContainerName)
if [ -z "$SA" ] || [ -z "$DOCS" ]; then
  echo "デプロイの出力を取得できません。リソースグループ名とサインインの状態を確かめてください: $RG" >&2
  rm -rf "$WORK"
  exit 2
fi

# trap から呼ぶ。shellcheck の版によっては、呼ばれない関数と誤って判定される
# shellcheck disable=SC2317,SC2329
cleanup() {
  if [ "$UPLOADED" = 1 ]; then
    az storage blob delete --account-name "$SA" -c "$DOCS" -n "$BLOB" \
      --auth-mode login -o none 2>/dev/null
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "== 設定 ($SA) =="
account() { az storage account show -g "$RG" -n "$SA" --query "$1" -o tsv; }
check "共有キー認証" false "$(account allowSharedKeyAccess)"
check "匿名アクセスの許可" false "$(account allowBlobPublicAccess)"
check "HTTPS 必須" true "$(account enableHttpsTrafficOnly)"
check "TLS の最小バージョン" TLS1_2 "$(account minimumTlsVersion)"

service() {
  az storage account blob-service-properties show -g "$RG" -n "$SA" --query "$1" -o tsv
}
check "Blob の論理削除" true "$(service deleteRetentionPolicy.enabled)"
check "コンテナーの論理削除" true "$(service containerDeleteRetentionPolicy.enabled)"
check "バージョニング" true "$(service isVersioningEnabled)"

for rule in tier-reports delete-old-versions; do
  check "ライフサイクルルール $rule" true "$(az storage account management-policy show \
    -g "$RG" --account-name "$SA" --query "policy.rules[?name=='$rule'] | [0].enabled" -o tsv)"
done

echo "== 動作 =="
upload() {
  printf '%s\n' "$1" > "$WORK/upload.txt"
  az storage blob upload --account-name "$SA" -c "$DOCS" -n "$BLOB" -f "$WORK/upload.txt" \
    --overwrite --auth-mode login --no-progress -o none
}
if upload "version 1"; then
  UPLOADED=1
  ok "Microsoft Entra ID 認証での書き込み"
else
  ng "Microsoft Entra ID 認証での書き込み (ロールの反映には最大 10 分ほどかかる)"
  echo "失敗 $FAILED 件。残りの動作確認は省略しました"
  exit 1
fi
if upload "version 2"; then
  check "上書き後のバージョンの数" 2 "$(az storage blob list --account-name "$SA" -c "$DOCS" \
    --prefix "$BLOB" --include v --auth-mode login --query 'length(@)' -o tsv)"
else
  ng "Blob の上書き"
fi

URL="https://$SA.blob.core.windows.net/$DOCS/$BLOB"
STATUS=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$URL")
case "$STATUS" in
  401 | 403 | 404 | 409) ok "匿名アクセスの拒否: HTTP $STATUS" ;;
  *) ng "匿名アクセスの拒否: HTTP $STATUS" ;;
esac

# Cloud Shell と Linux の GNU date を前提にし、失敗したら macOS の date の書き方を使う
EXPIRY=$(date -u -d '+10 min' '+%Y-%m-%dT%H:%MZ' 2>/dev/null ||
  date -u -v '+10M' '+%Y-%m-%dT%H:%MZ')
SAS=$(az storage blob generate-sas --account-name "$SA" -c "$DOCS" -n "$BLOB" \
  --permissions r --expiry "$EXPIRY" --https-only --auth-mode login --as-user -o tsv)
if [ -z "$SAS" ]; then
  ng "ユーザー委任 SAS の発行"
else
  ok "ユーザー委任 SAS の発行"
  check "SAS での読み取り" 200 \
    "$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$URL?$SAS")"
  check "読み取り専用の SAS での書き込みの拒否" 403 \
    "$(curl -s -m 20 -o /dev/null -w '%{http_code}' -X PUT \
      -H 'x-ms-blob-type: BlockBlob' --data 'tampered' "$URL?$SAS")"
fi

if [ "$FAILED" -gt 0 ]; then
  echo "失敗 $FAILED 件。README のトラブルシュートを見てください"
  exit 1
fi
echo "すべて成功しました"
