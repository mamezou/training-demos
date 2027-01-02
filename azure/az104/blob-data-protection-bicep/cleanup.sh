#!/usr/bin/env bash
# ハンズオンのリソースグループを、中身とタグを確かめてから削除する。
# 使い方: bash cleanup.sh [リソースグループ名]
set -euo pipefail

RG="${1:-rg-lab-az104-blob-protection}"
LAB_TAG=az104-blob-data-protection

EXISTS=$(az group exists -n "$RG")
if [ "$EXISTS" = "false" ]; then
  echo "リソースグループ $RG はありません。削除は不要です"
  exit 0
fi

# 別のリソースグループを誤って消さないように、手順 2 で付けたタグを確かめる
TAG=$(az group show -n "$RG" --query tags.lab -o tsv)
if [ "$TAG" != "$LAB_TAG" ]; then
  echo "中止: $RG にタグ lab=$LAB_TAG がありません。このハンズオンで作ったものか確かめてください" >&2
  exit 1
fi

echo "次のリソースを、リソースグループ $RG ごと削除します"
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
echo "Storage Account の中の Blob、過去のバージョン、論理削除されたデータもすべて消えます"

read -rp "続けるには、リソースグループ名を入力してください: " ANSWER
if [ "$ANSWER" != "$RG" ]; then
  echo "中止しました。何も削除していません"
  exit 1
fi

az group delete -n "$RG" --yes

if [ "$(az group exists -n "$RG")" = "false" ]; then
  echo "削除が完了しました"
else
  echo "リソースグループが残っています。README の「削除」を見て原因を確かめてください" >&2
  exit 1
fi
