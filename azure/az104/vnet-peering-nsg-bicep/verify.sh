#!/bin/sh
# 拠点 A の VM の中から、拠点 B の VM の 80 番と 22 番へ接続できるかを確かめる。
# az vm run-command invoke から実行する。
# 引数: 拠点 B の VM のプライベート IP アドレス
set -u

TARGET="${1:?拠点 B の VM の IP アドレスを指定してください}"

echo "接続元: $(hostname) / 接続先: $TARGET"

BODY=$(curl -s -f -m 5 "http://$TARGET/")
case $? in
  0) echo "HTTP 80: 接続できた ($BODY)" ;;
  7) echo "HTTP 80: 接続を拒否された (VM には届いたが、Web サーバーが動いていない)" ;;
  28) echo "HTTP 80: 応答なし (途中で破棄された)" ;;
  *) echo "HTTP 80: 失敗" ;;
esac

# SSH にはログインせず、TCP の接続だけを試す。timeout は時間切れのとき 124 を返す
# shellcheck disable=SC2016
timeout 5 bash -c 'exec 3<>"/dev/tcp/$1/22"' _ "$TARGET" 2>/dev/null
case $? in
  0) echo "SSH 22: 接続できた" ;;
  124) echo "SSH 22: 応答なし (途中で破棄された)" ;;
  *) echo "SSH 22: 失敗" ;;
esac
