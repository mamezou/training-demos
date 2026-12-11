# AZ-900 Azure Fundamentals 受講者向け配布資料

| ラボ | 資料 |
| --- | --- |
| Lab 1 | [Azure ポータル探索](lab01-portal.md) |
| Lab 2 | [VM 作成・接続・ネットワークアクセス構成](lab02-vm-network.md) |
| Lab 3 | [ストレージアカウント & Blob 操作](lab03-storage.md) |
| Lab 3 追加演習 | [Blob Storageで静的Webサイトを公開する](lab03-extra.md) |
| Lab 4 | [タグ・ロック・ポリシー設定](lab04-governance.md) |
| Lab 5 | [Cloud Shell & テンプレートデプロイ（オプション）](lab05-cloudshell.md) |

## 演習の後片付け

すべてのラボが終わったら、自分のリソースグループ `rg-az900-studentXX` で、自分で作成した次のリソースを削除します。事前構築済みのリソース（VNet、NSG、パブリック IP、`staz900studentXXYYYYMMDD`）は削除しないでください。

- 仮想マシン `vm-studentXX`（OS ディスクとネットワーク インターフェイスも一緒に削除）
- ストレージアカウント `stlab03studentXX`、`stlab05studentXX`、`stlab05bstudentXX`（作成した場合）
