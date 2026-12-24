# monitor-backup-bicep

Linux VMを1台作り、Azure Monitorで監視し、障害を起こしてアラートを受け取り、Azure BackupからファイルとVMを復元するハンズオンです。環境はBicepで作ります。AZ-104の「Azureリソースの監視と保守」の範囲を、障害対応の流れに沿って練習します。

教材・検証用の構成です。可用性ゾーンやプライベートエンドポイントなどを省いているため、本番環境には使わないでください。

> このハンズオンのテンプレートと手順は、2026年12月時点の公式ドキュメントをもとに作成し、ファイル同士の整合だけを確かめています。Azureへの実際のデプロイは行っていません。画面の名称、待ち時間、出力は、実際と異なることがあります。

## 学習目標

- Azure Monitorエージェントとデータ収集ルール(DCR)で、VMのログをLog Analyticsワークスペースに集める
- メトリックアラートとログアラートの違いを説明し、アクショングループで通知を受け取る
- KQLで障害の発生時刻と影響を調べる
- Recovery Servicesコンテナーとバックアップポリシーで、VMをバックアップする
- 障害の大きさに応じて、ファイルの回復とVMの復元を使い分ける
- 論理的な削除(soft delete)を踏まえて、バックアップを正しい順序で片付ける

## 既存の教材との関係

次の内容は既存の教材にあるため、ここでは詳しく扱いません。

- ポータルでのアラートルールの作成と、コンテナーの既定のポリシー(DefaultPolicy): [AZ-104のデモの構成図](../README.md)の「Azure Monitorのアラートとログ分析」と「Recovery Servicesコンテナーによるバックアップ」
- NSGの規則の評価順と負荷分散: [lb-nsg-vm-tf](../lb-nsg-vm-tf/)
- Bastionでの接続: [AZ-104のデモの構成図](../README.md)の「仮想マシンへの接続」
- Azureファイル共有のスナップショットからの復元: [AZ-104のデモの構成図](../README.md)の「Azureファイル共有とスナップショット」

## 構成図

図の元データは[architecture.drawio](architecture.drawio)です。[draw.io](https://app.diagrams.net/)で開けます。次の図は、その流れを簡単にしたものです。

```mermaid
flowchart LR
  learner["受講者"]
  subgraph rg["リソースグループ rg-az104-monitor-backup"]
    vm["VM<br/>vm-az104mon"]
    dcr["データ収集ルール<br/>dcr-az104mon"]
    log["Log Analytics<br/>log-az104mon"]
    alert["アラートルール 3 本"]
    ag["アクショングループ<br/>ag-az104mon"]
    rsv["Recovery Services コンテナー<br/>rsv-az104mon"]
    restored["復元した VM<br/>vm-az104mon-restored"]
  end
  learner -->|SSH| vm
  vm -->|① ログ| dcr --> log
  vm -->|② メトリック| alert
  log -->|③ KQL で評価| alert
  alert --> ag -->|④ メール| learner
  vm -->|⑤ バックアップ| rsv
  rsv -.->|⑥ ファイルの回復| vm
  rsv -.->|⑦ VM の復元| restored
```

`<prefix>`の既定値は`az104mon`です。

| 要素 | 名前 | 内容 |
|---|---|---|
| VM | `vm-<prefix>` | Ubuntu 24.04、既定のサイズは`Standard_B2s`、トラステッド起動。NICは`nic-<prefix>`、OSディスクは`osdisk-<prefix>` |
| 仮想ネットワーク | `vnet-<prefix>` | サブネットは`snet-vm`。`defaultOutboundAccess: false`にしているので、パブリックIPのないVMはインターネットに出られない |
| NSG | `nsg-<prefix>` | 受信規則は`Allow-SSH-From-Lab`(自分のIPアドレスからのTCP 22)だけ |
| パブリックIP | `pip-<prefix>` | SSHと、エージェントやファイルの回復の送信に使う |
| Log Analyticsワークスペース | `log-<prefix>` | 保持は30日、取り込みの上限は1日1 GB |
| データ収集ルール | `dcr-<prefix>` | CPU・メモリ・ディスクを60秒ごとに、syslogをWarning以上だけ集める。`dcra-<prefix>`でVMに関連付ける |
| メトリックアラート | `alert-<prefix>-cpu-high` | CPU使用率の5分平均が80%を超えた。重大度2 |
| ログアラート | `alert-<prefix>-data-missing` | 演習用データが無いというエラーがsyslogにある。重大度1 |
| ログアラート | `alert-<prefix>-heartbeat-lost` | ハートビートが10分以上届いていない。重大度0 |
| アクショングループ | `ag-<prefix>` | メールで通知する |
| Recovery Servicesコンテナー | `rsv-<prefix>` | ローカル冗長(LRS) |
| バックアップポリシー | `policy-vm-daily` | 拡張ポリシー。毎日3:00(JST)に取得し、7日間保持。インスタント復元のスナップショットは2日間 |
| ストレージアカウント | `st<自動生成の文字列>` | VMを復元するときのステージング場所 |

VMの中には、[cloud-init.yaml](cloud-init.yaml)で次のものを置きます。

- `/srv/lab-data/orders.csv`: 復元の対象にするデータ
- `lab-health.timer`: 1分ごとに`orders.csv`を確かめ、無ければsyslogに`LAB_DATA_MISSING`を書く
- `/usr/local/sbin/lab-cpu-load`: 15分間、すべてのvCPUに負荷をかける

## 前提条件

- Azureサブスクリプション(従量課金)
- サブスクリプションの`共同作成者`以上の権限。Azure Backupはスナップショット用のリソースグループを別に作るため、リソースグループだけの権限では足りないことがある
- 通知を受け取れるメールアドレス
- Bash、Azure CLI(`az bicep`を含む)、Git、OpenSSHクライアント、curl。手元のPCかAzure Cloud Shellで使う
- 待ち時間。ログの到着とアラートの発生・解決を待つ時間が、手順5〜9の合計で50〜85分ある。初回のバックアップ(手順6)とVMの復元(手順9)の時間は別にかかり、それぞれ数時間になることがある
- 片付けの期間。バックアップデータは削除しても既定で14日間残るため、コンテナーの削除がその後になることがある([削除](#削除))

Cloud Shellは、セッションが変わると送信元のIPアドレスも変わることがあります。SSHがつながらなくなったら[トラブルシュート](#トラブルシュート)の1を見てください。

### 課金の目安

金額は2026年12月に調べた東日本リージョンの参考値(USD)です。始める前に、公式の料金ページで確かめてください。

| リソース | 課金の単位 | 目安と確認先 |
|---|---|---|
| VM `Standard_B2s`(Linux) | 起動している時間 | 1台あたり約0.054ドル/時間。手順9の後は、元のVMを消すまで停止(割り当て解除)にしておく。[Linux VMの料金](https://azure.microsoft.com/pricing/details/virtual-machines/linux/) |
| OSディスク(Standard SSD、30 GiB) | 1本ごとの月額 | VMの停止中もかかる。復元後は2本になる。[マネージドディスクの料金](https://azure.microsoft.com/pricing/details/managed-disks/) |
| パブリックIP(Standard) | 時間 | 約0.005ドル/時間。[IPアドレスの料金](https://azure.microsoft.com/pricing/details/ip-addresses/) |
| Log Analytics、アラートルール | 取り込み量、ルールの数と評価の頻度 | この演習の取り込みは少量。[Azure Monitorの料金](https://azure.microsoft.com/pricing/details/monitor/) |
| Azure Backup | 保護するインスタンスの月額、バックアップの保存量、スナップショットの保存量 | 使用量50 GB以下の区分になる。[Azure Backupの料金](https://azure.microsoft.com/pricing/details/backup/) |

VMの現在の単価は、サインインしなくても次のコマンドで調べられます。

```bash
curl -sG "https://prices.azure.com/api/retail/prices" \
  --data-urlencode "\$filter=armRegionName eq 'japaneast' and armSkuName eq 'Standard_B2s' and priceType eq 'Consumption'" \
  | python3 -c 'import json,sys; [print(i["productName"], i["meterName"], i["retailPrice"], i["unitOfMeasure"]) for i in json.load(sys.stdin)["Items"]]'
```

論理的な削除の状態にあるバックアップデータは、コンテナーに保存した分なら既定の14日間は保持料金がかかりません。スナップショットの分は、消えるまで課金が続きます。

## 構築手順

以降のコマンドは、同じBashのセッションで実行します。セッションが切れたら、手順2と手順4の変数と関数の設定をやり直してください。手順8-1より後なら、そこで控えた時刻も`DELETED_AT`に入れ直します。

### 1. クローンしてサインインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/monitor-backup-bicep
az login
az account set --subscription "<使うサブスクリプションの名前>"
az account show --query name -o tsv
```

Cloud Shellでは`az login`は不要です。

**期待結果**: 最後のコマンドで、使うサブスクリプションの名前が表示される。

### 2. SSH鍵と変数を用意する

秘密鍵はリポジトリの外(`~/.ssh`)に作ります。メールアドレスは、ファイルに書かず変数で渡します。

```bash
SSH_KEY=~/.ssh/az104_lab
[ -f "$SSH_KEY" ] || ssh-keygen -t rsa -b 4096 -f "$SSH_KEY" -N "" -C az104-lab

RG=rg-az104-monitor-backup
LOCATION=japaneast
MY_IP=$(curl -s https://api.ipify.org)
read -rp "通知を受け取るメールアドレス: " ALERT_EMAIL
echo "$MY_IP"
```

リソースプロバイダーを登録します。登録済みなら、何も変わりません。

```bash
for p in Microsoft.Compute Microsoft.Network Microsoft.Storage Microsoft.Insights \
         Microsoft.OperationalInsights Microsoft.RecoveryServices; do
  az provider register --namespace "$p" --wait
done
```

**期待結果**: `echo`で自分のグローバルIPv4アドレスが表示され、プロバイダーの登録がエラーなく終わる。

### 3. デプロイする

まず`what-if`で、何が作られるかを確かめます。

```bash
az group create -n "$RG" -l "$LOCATION" -o table

az deployment group what-if -g "$RG" -n lab -f main.bicep \
  -p sshPublicKey="$(cat "$SSH_KEY.pub")" \
     sshSourceAddress="$MY_IP/32" \
     alertEmail="$ALERT_EMAIL"
```

問題がなければデプロイします。

```bash
az deployment group create -g "$RG" -n lab -f main.bicep \
  -p sshPublicKey="$(cat "$SSH_KEY.pub")" \
     sshSourceAddress="$MY_IP/32" \
     alertEmail="$ALERT_EMAIL" \
  --query properties.provisioningState -o tsv
```

変えられるパラメーターは次のとおりです。

| パラメーター | 既定値 | 内容 |
|---|---|---|
| `location` | リソースグループのリージョン | リソースを作るリージョン |
| `prefix` | `az104mon` | リソース名に付ける文字列(英小文字と数字で3〜12文字) |
| `vmSize` | `Standard_B2s` | VMのサイズ |
| `adminUsername` | `labuser` | VMの管理者ユーザー名 |
| `sshPublicKey` | なし(必須) | SSH公開鍵 |
| `sshSourceAddress` | なし(必須) | SSHを許可する送信元。`/32`を付ける |
| `alertEmail` | なし(必須) | 通知先のメールアドレス |

**期待結果**: `Succeeded`と表示される。アクショングループに追加されたことを知らせるメールが届く。

### 4. 出力を変数に入れ、VMに接続する

```bash
out() { az deployment group show -g "$RG" -n lab --query "properties.outputs.$1.value" -o tsv; }

VM=$(out vmName)
ADMIN=$(out adminUsername)
PIP_ADDRESS=$(out publicIpAddress)
PIP=$(out publicIpName)
NIC=$(out nicName)
NSG=$(out nsgName)
VNET=$(out vnetName)
SUBNET=$(out subnetName)
WORKSPACE=$(out workspaceName)
VAULT=$(out vaultName)
POLICY=$(out backupPolicyName)
STORAGE=$(out storageAccountName)
RESTORED_VM="$VM-restored"

vmssh() { ssh -i "$SSH_KEY" -o StrictHostKeyChecking=accept-new "$ADMIN@$PIP_ADDRESS" "$@"; }

# データを消した時刻(手順8-1のDELETED_AT)より前で、最も新しい復旧ポイントの名前を返す
pick_rp() {
  az backup recoverypoint list -g "$RG" --vault-name "$VAULT" \
    --container-name "$VM" --item-name "$VM" \
    --backup-management-type AzureIaasVM --workload-type VM \
    --query "sort_by([?properties.recoveryPointTime<'${DELETED_AT:?手順8-1の時刻を入れてください}'], &properties.recoveryPointTime)[-1].name" \
    -o tsv
}

vmssh 'cloud-init status --wait; systemctl is-active lab-health.timer; cat /srv/lab-data/orders.csv'
```

`pick_rp`は手順8と手順9で使います。ここでは定義するだけです。

**期待結果**: `status: done`、`active`、1001から1003までの3件の注文が表示される。

### 5. ログが届いていることを確かめる

デプロイから10分ほど待ちます。Azureポータルで`log-az104mon`を開き、[ログ]をKQLモードにして、次のクエリを実行します。

```kusto
Heartbeat
| where TimeGenerated > ago(30m)
| summarize Beats = count(), LastBeat = max(TimeGenerated) by Computer
```

**期待結果**: `vm-az104mon`の行が1つ表示され、`LastBeat`が数分以内になっている。

エージェントが動き始める前に`alert-az104mon-heartbeat-lost`が評価され、最初に1回発報することがあります。ハートビートが届けば、自動で解決済みになります。

### 6. バックアップを取る

復元したデータがバックアップから来たことを後で見分けられるように、先に4件目の注文を足します。

```bash
vmssh 'echo "1004,ruler,7" | sudo tee -a /srv/lab-data/orders.csv && sync && sha256sum /srv/lab-data/orders.csv'
```

表示されたハッシュ値を控えます。次に、VMの保護を有効にして、すぐに1回目のバックアップを始めます。

```bash
az backup protection enable-for-vm -g "$RG" --vault-name "$VAULT" \
  --vm "$VM" --policy-name "$POLICY"

az backup protection backup-now -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" \
  --backup-management-type AzureIaasVM --workload-type VM \
  --retain-until "$(date -u -d '+7 days' +%d-%m-%Y)"
```

`--retain-until`は復旧ポイントを残す期限で、UTCの`日-月-年`で指定します([リファレンス](https://learn.microsoft.com/cli/azure/backup/protection))。macOSでは、日付の部分を`$(date -u -v+7d +%d-%m-%Y)`に変えてください。

ジョブと復旧ポイントを確かめます。

```bash
az backup job list -g "$RG" --vault-name "$VAULT" -o table

az backup recoverypoint list -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" \
  --backup-management-type AzureIaasVM --workload-type VM -o table
```

バックアップは、スナップショットの取得と、コンテナーへのデータの転送の順に進みます。スナップショットが取れて復旧ポイントが一覧に出れば、転送が終わる前でも、次に進んで復元を始められます。

**期待結果**: ジョブの一覧に`Backup`が`InProgress`または`Completed`で表示され、復旧ポイントが1件表示される。

## 障害シナリオ

次の3つの障害を順番に起こします。

| 障害 | 気付く手段 | 対応 |
|---|---|---|
| A. CPUの高負荷 | メトリックアラート | 原因のプロセスを止める |
| B. データの誤削除 | ログアラート | ファイルを回復する |
| C. VMの停止 | ログアラート(ハートビート) | 新しいVMとして復元する |

### 7. 障害A: CPUの高負荷でアラートを発報させる

```bash
vmssh 'sudo systemd-run --collect --unit=lab-cpu-load /usr/local/sbin/lab-cpu-load'
```

**アラート発報の確認**: 5〜10分待ち、次の3か所を見ます。

1. ポータルの`vm-az104mon` > [メトリック]で、`Percentage CPU`(平均)が80%を超えている
2. ポータルの[モニター] > [アラート]に、`alert-az104mon-cpu-high`が重大度2、アラートの状態[発生]で表示される
3. 件名にルール名を含むメールが届く

原因を調べて、負荷を止めます。

```bash
vmssh 'ps -eo pid,comm,%cpu --sort=-%cpu | head -5'
vmssh 'sudo systemctl stop lab-cpu-load'
```

**期待結果**: `ps`の上位に`yes`が2つ並ぶ。止めてから5〜10分ほどで、アラートの状態が[解決済み]になり、解決のメールが届く。

ポータルには、アラートの状態(発生・解決済み)とは別に、担当者が変えるユーザー応答(新規・確認済み・終了)があります。ユーザー応答を[確認済み]に変え、アラートの状態は変わらないことを見てください。

### 8. 障害B: データを消し、バックアップからファイルを回復する

#### 8-1. データを消す

消す直前の時刻(UTC)を記録してから、データを消します。

```bash
DELETED_AT=$(date -u +%Y-%m-%dT%H:%M:%S)
echo "$DELETED_AT"
vmssh 'sudo rm /srv/lab-data/orders.csv'
```

表示された時刻を控えます。復元に使う復旧ポイントを、この時刻より前のものから選びます。

**アラート発報の確認**: 5〜15分待ちます。`alert-az104mon-data-missing`が重大度1で発生し、メールが届きます。ここで[KQL演習](#kql演習)の演習2を行い、障害の開始時刻を調べてください。

#### 8-2. 回復用のスクリプトを受け取る

復旧ポイントをVMにマウントするスクリプトをダウンロードします。

```bash
RP=$(pick_rp)
echo "復旧ポイント: ${RP:?データを消す前の復旧ポイントがありません}"

RESTORE_DIR=$(mktemp -d)
(cd "$RESTORE_DIR" && az backup restore files mount-rp -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" --rp-name "$RP")

SCRIPT=$(find "$RESTORE_DIR" -type f \( -name '*.py' -o -name '*.sh' \) -exec basename {} \;)
if [ "$(printf '%s\n' "$SCRIPT" | grep -c .)" -eq 1 ]; then
  echo "スクリプト: $SCRIPT"
else
  echo "スクリプトを1つに特定できません。ls \"$RESTORE_DIR\" で中身を確かめてください"
fi
```

**期待結果**: 復旧ポイントの名前、パスワード、`スクリプト:`に続けてファイル名が1つ表示される。パスワードは次の手順で使う。

スクリプトの拡張子は、公式ドキュメントに`.py`と`.sh`の両方の例があるため、どちらでも見つかるようにしています。1つに特定できないときは、スクリプトのファイル名を`SCRIPT`に入れてから次に進みます。

最新の復旧ポイントを無条件に使わないのは、データを消した後に定期バックアップが動くと、最新の復旧ポイントにはデータが入っていないためです。

#### 8-3. VMでマウントして、ファイルを戻す

```bash
scp -i "$SSH_KEY" "$RESTORE_DIR/$SCRIPT" "$ADMIN@$PIP_ADDRESS:~/"
vmssh 'sudo apt-get update -qq && sudo apt-get install -y -qq open-iscsi lshw'
vmssh -t "chmod +x ~/'$SCRIPT' && sudo ~/'$SCRIPT'"
```

パスワードを聞かれたら、8-2で表示された値を入力します。マウントが終わると、マウント先の一覧が表示されます。スクリプトの案内に従って`Q`で抜けてください。抜けてもマウントは残ります。

マウント先は、スクリプトを実行したホームディレクトリの下に作られます。`orders.csv`を探し、内容を確かめます。

```bash
vmssh 'sudo find ~ -path "*/srv/lab-data/orders.csv" -exec sha256sum {} \; -exec cat {} \;'
```

**期待結果**: 手順6で控えたものと同じハッシュ値と、`1004,ruler,7`を含む4件の注文が表示される。

元の場所に戻します。

```bash
vmssh 'SRC=$(sudo find ~ -path "*/srv/lab-data/orders.csv" | head -1); \
  [ -n "$SRC" ] && sudo cp -p "$SRC" /srv/lab-data/orders.csv && sha256sum /srv/lab-data/orders.csv'
```

**期待結果**: 同じハッシュ値が表示される。15〜20分ほどで`alert-az104mon-data-missing`が[解決済み]になる。5分ごとに評価するログアラートは、条件を3回続けて満たさなくなると解決する。

#### 8-4. マウントを外す

```bash
az backup restore files unmount-rp -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" --rp-name "$RP"
rm -r "$RESTORE_DIR"
```

**期待結果**: エラーなく終わる。VMの中にマウント先のフォルダーが残っても、復旧ポイントとの接続は閉じている。

### 9. 障害C: VMを止め、新しいVMとして復元する

#### 9-1. VMを止める

VMが壊れて起動しない状況の代わりに、停止(割り当て解除)します。

```bash
az vm deallocate -g "$RG" -n "$VM"
```

**アラート発報の確認**: 10〜20分待ちます。`alert-az104mon-heartbeat-lost`が重大度0で発生し、メールが届きます。CPUのアラートは発生しません。止まったVMはメトリックを出さないので、CPUのしきい値だけではVMの停止に気付けないためです。

#### 9-2. 新しいVMとして復元する

手順8から時間がたつと、復旧ポイントが増えたり、保持期間が過ぎて消えたりします。手順8の値を使い回さず、復旧ポイントを選び直します。

```bash
RP=$(pick_rp)
az backup recoverypoint show -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" \
  --backup-management-type AzureIaasVM --workload-type VM \
  --name "${RP:?データを消す前の復旧ポイントがありません}" \
  --query '{name:name,time:properties.recoveryPointTime}' -o table
```

**期待結果**: 復旧ポイントが1件表示され、`Time`が手順6でバックアップを取った後、手順8-1で控えた時刻より前(どちらもUTC)になっている。

復旧ポイントがないと表示されたら、保持期間の7日が過ぎています。手順6の`az backup recoverypoint list`で一覧を見て、手順8-3でデータを戻した後の復旧ポイントの名前を`RP`に入れてください。

選んだ復旧ポイントから復元します。

```bash
JOB=$(az backup restore restore-disks -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" --rp-name "$RP" \
  --restore-mode AlternateLocation \
  --storage-account "$STORAGE" \
  --target-resource-group "$RG" \
  --target-vm-name "$RESTORED_VM" \
  --target-vnet-resource-group "$RG" \
  --target-vnet-name "$VNET" \
  --target-subnet-name "$SUBNET" \
  --query name -o tsv)

az backup job wait -g "$RG" --vault-name "$VAULT" -n "${JOB:?復元を開始できていません}"
az backup job show -g "$RG" --vault-name "$VAULT" -n "$JOB" \
  --query '{operation:properties.operation,status:properties.status}' -o table
az vm show -d -g "$RG" -n "$RESTORED_VM" --query '{name:name,power:powerState}' -o table
```

**期待結果**: ジョブが`Restore`、`Completed`と表示され、`vm-az104mon-restored`が`VM running`になる。

#### 9-3. パブリックIPを付け替えて、データを確かめる

復元したVMにはパブリックIPが付きません。元のVMから付け替えます。`--public-ip-address null`は、公式ドキュメントの[パブリックIPの関連付けを解除する手順](https://learn.microsoft.com/azure/virtual-network/ip-services/remove-public-ip-address-vm)にある指定方法です。

```bash
NEW_NIC=$(basename "$(az vm show -g "$RG" -n "$RESTORED_VM" \
  --query 'networkProfile.networkInterfaces[0].id' -o tsv)")
NEW_IPCONFIG=$(az network nic show -g "$RG" -n "$NEW_NIC" \
  --query 'ipConfigurations[0].name' -o tsv)

az network nic ip-config update -g "$RG" --nic-name "$NIC" -n ipconfig1 \
  --public-ip-address null -o none
az network nic ip-config update -g "$RG" --nic-name "$NEW_NIC" -n "$NEW_IPCONFIG" \
  --public-ip-address "$PIP" -o none

PIP_ADDRESS=$(az network public-ip show -g "$RG" -n "$PIP" --query ipAddress -o tsv)
ssh-keygen -R "$PIP_ADDRESS"
vmssh 'sha256sum /srv/lab-data/orders.csv; cat /srv/lab-data/orders.csv'
```

`pip-<prefix>`は静的割り当てなので、付け替えてもアドレスは変わりません。セッションをまたいでも正しい接続先になるように、付け替えた後のアドレスを取り直しています。

**期待結果**: 手順6と同じハッシュ値と、4件の注文が表示される。

#### 9-4. 復元で戻らないものを確かめる

```bash
az vm show -g "$RG" -n "$RESTORED_VM" --query '{identity:identity.type}' -o json
az vm extension list -g "$RG" --vm-name "$RESTORED_VM" --query '[].name' -o tsv
RESTORED_ID=$(az vm show -g "$RG" -n "$RESTORED_VM" --query id -o tsv)
az monitor data-collection rule association list --resource "$RESTORED_ID" --query '[].name' -o tsv
```

**期待結果**: DCRの関連付けが表示されない。元のVMのマネージドIDも引き継がれない。

復元で戻るのはディスクの中身です。監視とバックアップの設定は、元のVMのリソースIDに結び付いています。実際の運用では、復元したVMに次の作業をやり直す必要があります。

- マネージドIDの有効化と、必要なロールの割り当て
- Azure Monitorエージェントの導入と、DCRの関連付け
- アラートルールのスコープの変更と、バックアップの有効化

このため、`alert-az104mon-heartbeat-lost`は、元のVMを監視したまま[発生]の状態を続けます。片付けるまで待たずに止めたいときは、ポータルでルールを無効にします。

## KQL演習

`log-az104mon`の[ログ]で実行します。まず自分で書き、その後で解答例を見てください。

### 演習1: CPU使用率の推移

過去1時間のCPU使用率の平均を5分ごとにまとめ、折れ線グラフで表示してください。`Perf`テーブルを使います。

<details>
<summary>解答例</summary>

```kusto
Perf
| where TimeGenerated > ago(1h)
| where ObjectName == "Processor" and CounterName == "% Processor Time"
| where InstanceName in~ ("_Total", "total")
| summarize AvgCpu = avg(CounterValue) by bin(TimeGenerated, 5m), Computer
| render timechart
```

`bin()`で時刻を5分ごとに丸めてから集計します。手順7で負荷をかけた時間帯に山ができます。先に`where`で行を絞ると、読み取るデータが減ってクエリが速くなります。

</details>

### 演習2: 障害の開始時刻

`LAB_DATA_MISSING`のエラーが最初と最後に記録された時刻と、件数を求めてください。`Syslog`テーブルを使います。

<details>
<summary>解答例</summary>

```kusto
Syslog
| where TimeGenerated > ago(3h)
| where SyslogMessage has "LAB_DATA_MISSING"
| summarize FirstSeen = min(TimeGenerated), LastSeen = max(TimeGenerated), Count = count()
    by Computer, SeverityLevel
```

`FirstSeen`は、手順8-1でデータを消した時刻の1分以内になります。障害の前の復旧ポイントを選ぶときの根拠になります。`has`は単語の単位で探すので、`contains`より速く検索できます。

</details>

### 演習3: ハートビートが途切れたVM

過去24時間に一度でもハートビートがあり、直近10分は届いていないVMを一覧にしてください。

<details>
<summary>解答例</summary>

```kusto
Heartbeat
| where TimeGenerated > ago(24h)
| summarize LastBeat = max(TimeGenerated) by Computer, _ResourceId
| where LastBeat < ago(10m)
| extend MinutesSilent = datetime_diff("minute", now(), LastBeat)
```

手順9-1の後に実行すると、`vm-az104mon`が表示されます。`by`を付けた集計は、期間内に1件も記録がないVMの行を作りません。そのため、アラートルールの方では`by`を付けず、0件でも必ず1行を返すようにしています。

</details>

### 演習4: ディスクの最新の使用率

VMとマウント先ごとに、最新のディスク使用率だけを表示してください。

<details>
<summary>解答例</summary>

```kusto
Perf
| where TimeGenerated > ago(1h)
| where ObjectName == "Logical Disk" and CounterName == "% Used Space"
| summarize arg_max(TimeGenerated, CounterValue) by Computer, InstanceName
| project Computer, InstanceName, UsedPercent = round(CounterValue, 1), TimeGenerated
| order by UsedPercent desc
```

`arg_max()`は、グループごとに時刻が最大の行を取り出します。

</details>

## トラブルシュート

### 1. SSHがタイムアウトする

自分のIPアドレスが変わった可能性があります。NSGの規則を今のアドレスに直します。

```bash
MY_IP=$(curl -s https://api.ipify.org)
az network nsg rule update -g "$RG" --nsg-name "$NSG" -n Allow-SSH-From-Lab \
  --source-address-prefixes "$MY_IP/32" -o none
```

それでもつながらなければ、`az vm get-instance-view -g "$RG" -n "$VM" --query 'instanceView.statuses[].displayStatus'`でVMが起動しているかを見ます。会社のネットワークが外向きのTCP 22を塞いでいるときは、Cloud Shellを使います。

### 2. デプロイが`SkuNotAvailable`やクォータの超過で失敗する

`az vm list-skus -l "$LOCATION" --size Standard_B2 -o table`で、制限のないサイズを探します。手順3のコマンドの`-p`に`vmSize=<選んだサイズ>`を足して、もう一度実行します。第2世代とトラステッド起動に対応した、x64のサイズを選んでください。

### 3. `Heartbeat`が0件のままになる

次の順に確かめます。

1. エージェントが導入できているか: `az vm extension show -g "$RG" --vm-name "$VM" -n AzureMonitorLinuxAgent --query provisioningState -o tsv`
2. DCRが関連付いているか: `az monitor data-collection rule association list --resource "$(az vm show -g "$RG" -n "$VM" --query id -o tsv)" -o table`
3. VMからインターネットへ出られるか: `vmssh 'curl -sI https://learn.microsoft.com | head -1'`

エージェントを入れるだけでは、ログは集まりません。DCRの関連付けも必要です。

### 4. アラートは発生したのにメールが来ない

迷惑メールのフォルダーを確かめます。次に、`az monitor action-group show -g "$RG" -n ag-az104mon --query 'emailReceivers[].status'`が`Enabled`かを見ます。`Disabled`なら、メールの登録解除のリンクを押した可能性があります。ポータルのアクショングループの[テスト]から、通知だけを試せます。

### 5. ログアラートが発生しない

`Syslog | where SyslogMessage has "LAB_DATA_MISSING"`の結果があるかを見ます。

- 結果がある: 取り込みの遅れと5分ごとの評価を合わせて、15分ほど待つ
- 結果がない: `vmssh 'systemctl status lab-health.timer --no-pager; journalctl -t lab-health -n 5 --no-pager'`で、VMの中に記録があるかを見る。記録があればトラブルシュート3に進む

### 6. ファイル回復のスクリプトが接続に失敗する

スクリプトは、復旧ポイントにiSCSI(TCP 3260)で接続します。NSGやファイアウォールが、送信のTCP 3260と443を塞いでいないかを確かめます。スクリプトとパスワードには期限があるので、時間がたったときは手順8-2からやり直します。

### 7. VMの復元ジョブが失敗する

`az backup job show -g "$RG" --vault-name "$VAULT" -n "$JOB" --query properties.errorDetails`で原因を見ます。`vm-az104mon-restored`が既にある場合は、`RESTORED_VM`を別の名前に変えます。ストレージアカウントとVNetは、コンテナーと同じリージョンのものを指定します。

### 8. 作り直しのデプロイで、コンテナーの作成に失敗する

現在のSecure by Defaultの仕様では、前回のコンテナーが論理的な削除の状態で残っていても、保持期間中に同じリソースグループへ同名のコンテナーを作成できます。そのため、論理削除のコンテナーが残っているだけで、同名の作成が必ず失敗するわけではありません。失敗したときは、デプロイのエラーメッセージで原因を確かめます。

前回のバックアップ項目やコンテナーが論理削除の状態で残っていると、古い項目の復旧・再保護と新しい演習の区別が付きにくくなります。`az backup deleted-vault list --location "$LOCATION" -o table`で残っているコンテナーを確かめられます。演習を最初からやり直すときは、必須ではありませんが、手順3の`-p`に`prefix=az104mon2`のような別の値を足して名前を分けるのが確実です。

## 理解度確認問題

AZ-104の出題形式に合わせた自作の問題です。答えは1つですが、「2つ選ぶ」とある問題は2つ選びます。

### 問1

VMのゲストOSのsyslogを、Log Analyticsワークスペースに集めます。必要なものを2つ選んでください。

- A. Azure Monitorエージェント
- B. VMに関連付けたデータ収集ルール(DCR)
- C. アクショングループ
- D. Recovery Servicesコンテナー

<details>
<summary>正解と解説</summary>

**正解: A、B**

- A: ゲストOSの中のログを読み取って送る。
- B: 何を集めてどこへ送るかを決める。エージェントだけでは収集が始まらない。
- C(誤り): アラートが発生したときの通知や処理の宛先で、ログの収集には関係しない。
- D(誤り): バックアップのデータと設定を保存する場所で、ログの宛先ではない。

</details>

### 問2

VMのCPU使用率が5分間の平均で80%を超えたら、できるだけ早く通知します。ゲストOSには何も導入しません。何を使いますか。

- A. ログアラート
- B. アクティビティログアラート
- C. メトリックアラート
- D. サービス正常性アラート

<details>
<summary>正解と解説</summary>

**正解: C**

- C: `Percentage CPU`はホスト側で集まるプラットフォームメトリックなので、エージェントなしで1分ごとに評価できる。
- A(誤り): ログをワークスペースに集めるためのエージェントが必要で、取り込みの分だけ遅れる。
- B(誤り): VMの作成や停止など、リソースへの操作の記録を対象にする。CPU使用率は扱わない。
- D(誤り): Azureのサービス側の障害や計画メンテナンスを知らせる。個々のVMの負荷は扱わない。

</details>

### 問3

毎週日曜の2:00〜4:00に計画メンテナンスがあります。この間、アラートは記録に残し、メールの通知だけを止めます。管理の手間が最も少ない方法はどれですか。

- A. 毎週、アラートルールを無効にして、終わったら有効に戻す
- B. 通知を抑制するアラート処理ルールを、繰り返しのスケジュールで作る
- C. アクショングループを毎週削除して作り直す
- D. アラートルールのしきい値を100%に上げる

<details>
<summary>正解と解説</summary>

**正解: B**

- B: アラート処理ルールは、発生したアラートのアクショングループを抑制できる。アラート自体は記録に残り、スケジュールも指定できる。
- A(誤り): 無効の間はアラートが発生せず、記録に残らない。毎週の作業も必要になる。
- C(誤り): 通知は止まるが手間が大きく、同じアクショングループを使うほかのルールにも影響する。
- D(誤り): メンテナンスの時間以外も含めて、検知できなくなる。

</details>

### 問4

次のクエリの結果はどれですか。

```kusto
Heartbeat
| where TimeGenerated > ago(1d)
| summarize LastBeat = max(TimeGenerated) by Computer
| where LastBeat < ago(15m)
```

- A. 過去15分間にハートビートを送ったコンピューター
- B. 過去1日に一度もハートビートを送っていないコンピューター
- C. 過去1日のハートビートの件数
- D. 過去1日にハートビートを送ったが、直近の15分は送っていないコンピューター

<details>
<summary>正解と解説</summary>

**正解: D**

- D: コンピューターごとに最後の時刻を求め、それが15分より前のものだけを残している。
- A(誤り): 条件が逆。`LastBeat >= ago(15m)`なら、この意味になる。
- B(誤り): 期間内に1件も記録がないコンピューターは、集計の行が作られないので表示されない。
- C(誤り): 件数を求めるなら`count()`を使う。

</details>

### 問5

東日本リージョンのVMを、Recovery Servicesコンテナーにバックアップします。リソースグループは`RG1`にVM、`RG2`にコンテナーがあります。どの条件が必要ですか。

- A. コンテナーが東日本リージョンにある
- B. コンテナーが`RG1`にある
- C. コンテナーが西日本リージョンにある
- D. VMが停止(割り当て解除)している

<details>
<summary>正解と解説</summary>

**正解: A**

- A: Azure VMのバックアップでは、VMとコンテナーが同じリージョンになければならない。
- B(誤り): 同じサブスクリプションとリージョンなら、リソースグループは別でもよい。
- C(誤り): 別のリージョンのコンテナーは選べない。ペアのリージョンに複製したいときは、同じリージョンのコンテナーをgeo冗長にする。
- D(誤り): 起動中のVMもバックアップできる。

</details>

### 問6

Linux VMの設定ファイルを1つ、誤って消しました。VMは動いていて、ほかのデータは昨日から更新されています。最も影響が少ない復元の方法はどれですか。

- A. 既存のディスクを置き換える
- B. 新しいVMを作成し、元のVMを削除する
- C. ファイルの回復で復旧ポイントをマウントし、必要なファイルだけをコピーする
- D. Azure Site Recoveryでフェールオーバーする

<details>
<summary>正解と解説</summary>

**正解: C**

- C: 復旧ポイントをボリュームとしてマウントできるので、VMを止めずに1つのファイルだけを戻せる。
- A(誤り): ディスク全体が復旧ポイントの時点に戻り、その後の更新が失われる。VMの停止も必要になる。
- B(誤り): 1つのファイルのためには影響が大きく、昨日からの更新も失われる。
- D(誤り): リージョン障害などに備えて、VM全体を複製先に切り替える機能で、ファイル単位の復元には使わない。

</details>

### 問7

コンテナーの冗長性がgeo冗長(GRS)になっています。既に複数のVMを保護しています。ローカル冗長(LRS)に変えるには、どうしますか。

- A. コンテナーのプロパティで、いつでもLRSに変えられる
- B. LRSの新しいコンテナーを作り、VMをそちらで保護し直す
- C. バックアップポリシーの保持期間を短くする
- D. ストレージアカウントの冗長性を変える

<details>
<summary>正解と解説</summary>

**正解: B**

- B: 冗長性は、最初の項目を保護する前に決める必要がある。保護した後に変えるなら、別のコンテナーを用意する。
- A(誤り): 項目を保護した後は、設定を変えられない。
- C(誤り): 保持期間は保存量に影響するが、冗長性は変わらない。
- D(誤り): コンテナーのストレージはAzureが管理していて、利用者のストレージアカウントではない。

</details>

### 問8

VMを使わなくなりました。VMは削除しますが、監査のため、今ある復旧ポイントは残します。新しいバックアップは取りません。どの操作を選びますか。

- A. バックアップを停止し、バックアップデータを保持する
- B. バックアップを停止し、バックアップデータを削除する
- C. Recovery Servicesコンテナーを削除する
- D. 論理的な削除に任せ、データを削除してそのままにする

<details>
<summary>正解と解説</summary>

**正解: A**

- A: 以後のバックアップが止まり、既存の復旧ポイントは残る。残している間は料金がかかる。
- B(誤り): 復旧ポイントが削除の対象になり、論理的な削除の保持期間が過ぎると消える。
- C(誤り): 保護中の項目があるコンテナーは削除できない。できたとしても、データを残す要件に合わない。
- D(誤り): 論理的な削除は、誤操作から戻すための期限付きの猶予で、既定では14日で完全に消える。

</details>

### 問9

VMのバックアップデータを削除した直後に、リソースグループを削除しようとしたところ、Recovery Servicesコンテナーが原因で失敗しました。最も可能性が高い原因はどれですか。

- A. アクショングループが残っている
- B. Log Analyticsワークスペースにログが残っている
- C. VMのNSGにSSHを許可する規則がある
- D. バックアップ項目が論理的な削除の状態で残っている

<details>
<summary>正解と解説</summary>

**正解: D**

- D: 削除したバックアップデータは、既定で14日間、論理的な削除の状態で残る。この項目があると、コンテナーの完全な削除が妨げられる。
- A(誤り): アクショングループは、リソースグループと一緒に削除される。
- B(誤り): ワークスペースは、ログが残っていても削除できる。
- C(誤り): NSGの規則は、コンテナーの削除に関係しない。

</details>

### 問10

VMを新しいVMとして復元しました。元のVMに設定していたアラートとログの収集を、復元したVMでも続けます。何が必要ですか。

- A. 何も必要ない。設定は復旧ポイントに含まれる
- B. エージェントとDCRの関連付けを設定し、アラートの対象に新しいVMを加える
- C. Log Analyticsワークスペースを作り直す
- D. コンテナーの論理的な削除を有効にする

<details>
<summary>正解と解説</summary>

**正解: B**

- B: 復元したVMは、別のリソースIDを持つ新しいリソースになる。元のVMのIDに結び付いた設定は引き継がれない。
- A(誤り): 復旧ポイントに含まれるのはディスクの中身とVMの構成で、DCRの関連付けやアラートルールは含まれない。
- C(誤り): 同じワークスペースをそのまま宛先に使える。
- D(誤り): 論理的な削除はバックアップデータを守る機能で、監視とは関係しない。

</details>

## 削除

リソースグループの削除から始めると、バックアップの残ったコンテナーが原因で失敗します。必ず次の順序で進めてください。

コマンドはブロックごとに実行し、エラーが出たら次のブロックに進まず、原因を直してから同じブロックをやり直します。`( set -e`で始まるブロックは、途中で失敗するとそこで止まります。括弧の中だけに効くので、ターミナルは閉じません。

### 削除1. バックアップを停止し、バックアップデータを削除する

実行中のジョブがないことを確かめます。

```bash
az backup job list -g "$RG" --vault-name "$VAULT" --status InProgress -o table
```

バックアップのジョブが残っていれば、終わるまで待つか、`az backup job stop -g "$RG" --vault-name "$VAULT" -n <ジョブ名>`で取り消します。次のコマンドは、この演習のバックアップデータを**すべて**削除します。

```bash
az backup protection disable -g "$RG" --vault-name "$VAULT" \
  --container-name "$VM" --item-name "$VM" \
  --backup-management-type AzureIaasVM --workload-type VM \
  --delete-backup-data true --yes
```

手順6でバックアップを有効にしていなければ、項目が見つからないというエラーになります。その場合は、そのまま削除2に進みます。

### 削除2. 論理的な削除の状態にある項目を確かめる

```bash
az backup item list -g "$RG" --vault-name "$VAULT" \
  --backup-management-type AzureIaasVM --workload-type VM \
  --query '[].{name:properties.friendlyName,state:properties.protectionState,softDeleted:properties.isScheduledForDeferredDelete,remaining:properties.deferredDeleteTimeRemaining}' \
  -o table
```

結果は次のように読みます。

| 表示 | 状態 | 次にすること |
|---|---|---|
| `SoftDeleted`が`True` | 論理的な削除の状態。`Remaining`は完全に消えるまでの残り時間 | この後のコマンドに進む |
| 項目はあるが、`SoftDeleted`が`True`でない(空欄を含む) | 削除がまだ終わっていないか、失敗している | 削除1のジョブの一覧を見て、終わってからもう一度確かめる。ポータルのコンテナーの[バックアップ項目]でも状態を見られる |
| 何も表示されない | バックアップ項目が残っていない | この後のコマンドに進む |

論理的な削除の状態の項目は、既定では14日後に完全に消えます。今のRecovery Servicesコンテナーでは論理的な削除を無効にできないので、待たずに完全に消すことはできません。古い記事にある「論理的な削除を無効にして、項目を元に戻してから、もう一度削除する」という手順は使えません。

誤って消したときは、この期間なら`az backup protection undelete`で元に戻せます。

コンテナーの削除を待つことになっても課金が続かないように、先にVMとパブリックIPを消します。手順9を行っていない場合や、復元に失敗した場合でも、実際にあるVMだけを消します。

```bash
( set -e
  VMS=$(az vm list -g "$RG" --query "[?name=='$VM' || name=='$RESTORED_VM'].name" -o tsv)
  for v in $VMS; do
    az vm delete -g "$RG" -n "$v" --yes
  done

  NICS=$(az network nic list -g "$RG" --query '[].name' -o tsv)
  for n in $NICS; do
    az network nic delete -g "$RG" -n "$n"
  done
  az network public-ip delete -g "$RG" -n "$PIP"

  DISKS=$(az disk list -g "$RG" --query "[?diskState=='Unattached'].name" -o tsv)
  for d in $DISKS; do
    az disk delete -g "$RG" -n "$d" --yes
  done
  echo "VMとネットワークの削除が終わりました"
)
```

**期待結果**: 最後に`VMとネットワークの削除が終わりました`と表示される。表示されなければ、途中のエラーを直して、同じブロックをもう一度実行する。

このリソースグループにあるNICと、どこにも接続されていないディスクをすべて消します。演習以外のリソースを入れている場合は、実行しないでください。

### 削除3. Instant Restore のスナップショットを選んで削除する

Azure Backupは、Instant Restoreに使うスナップショットを`Microsoft.Compute/restorePointCollections`として`AzureBackupRG_<リージョン>_<番号>`に作ります。VMやリソースグループを消しても、このスナップショットはポリシーに設定されたInstant Restore用の保持期間までは残り、残っている間はスナップショットのストレージ料金がかかります。コンテナー内のバックアップデータとは別なので、この演習では明示的に消します。

まず、この演習のVMの名前で始まるものだけを、作成元のVMと一緒に一覧します。

```bash
az restore-point collection list-all \
  --query "[?starts_with(name, 'AzureBackup_${VM}_')].{id:id,name:name,sourceVm:source.id}" \
  -o json
```

**確認**:

- 表示される`id`に`AzureBackupRG_`のリソースグループ名が含まれ、`name`がすべて`AzureBackup_${VM}_`で始まり、`sourceVm`がこの演習のリソースグループ(`$RG`)のVMであること(大文字と小文字の違いは無視してよい)。VMの名前は既定値のままだと全員同じなので、サブスクリプションを共有していると、ほかの人のVMのスナップショットも一覧に出る。1つでも混ざっていたら次のコマンドは実行せず、自分のものの`id`だけを`az resource delete --ids <ID>`で消す
- `AzureBackupRG_*`は、同じリージョンでバックアップするほかのVMと共有されることがある。リソースグループ自体は削除しない
- `[]`と表示されたら、`--query`を外して同じコマンドを実行し、`source`の`id`がこの演習のVMのものがないかを確かめる。[公式ドキュメント](https://learn.microsoft.com/azure/backup/backup-azure-troubleshoot-vm-backup-fails-snapshot-timeout)には、名前の形式を`AzureBackupRG_<VM名>_<番号>`と書いている箇所もある。見つかったら、そのIDだけを`az resource delete --ids <ID>`で消す。なければ、消すものはない

すべてこの演習のものだと確かめたら、一覧に出たrestore point collectionだけを削除します。

```bash
az resource list --resource-type Microsoft.Compute/restorePointCollections \
  --query "[?starts_with(name, 'AzureBackup_${VM}_')].id" -o tsv |
  while IFS= read -r id; do
    printf '%s\n' "$id"
    az resource delete --ids "$id"
  done
```

この操作で消えるのはInstant Restore用のスナップショットだけで、コンテナーへ転送済みのバックアップデータではありません。それでも、`AzureBackup_${VM}_`で始まらないものは消さないでください。

削除できたことを確かめます。

```bash
az resource list --resource-type Microsoft.Compute/restorePointCollections \
  --query "[?starts_with(name, 'AzureBackup_${VM}_')].{name:name,resourceGroup:resourceGroup}" \
  -o table
```

**期待結果**: 何も表示されない。

### 削除4. Recovery Servicesコンテナーを削除する

```bash
az version --query '"azure-cli"' -o tsv
az backup vault delete -g "$RG" -n "$VAULT" --yes
```

結果は、Azure CLIの版とコンテナーの状態で変わります。公式ドキュメントでも、ページによって説明が異なります。

- **成功した場合**: 論理的な削除の状態の項目だけが残るコンテナーは、コンテナーごと論理的な削除の状態に移る。保持期間が過ぎると完全に消える。削除5に進む
- **論理的な削除の項目が原因で失敗した場合**: Azure CLIを更新して、もう一度試す。それでも失敗するなら、削除2で項目が消えるまで(既定では削除から14日)待ち、同じコマンドを実行する。コンテナーは自動では消えないので、日付をカレンダーに入れておく

### 削除5. リソースグループを削除する

コンテナーが残っていないときだけ、リソースグループを削除します。

```bash
( set -e
  VAULTS=$(az backup vault list -g "$RG" --query '[].name' -o tsv)
  if [ -n "$VAULTS" ]; then
    echo "コンテナーが残っています。削除4に戻ってください: $VAULTS"
    exit 1
  fi
  az group delete -n "$RG" --yes
)
```

### 削除6. 残っているものがないかを確かめる

```bash
az group exists -n "$RG"
az resource list --tag lab=az104-monitor-backup -o table
az backup deleted-vault list --location "$LOCATION" -o table
az resource list --resource-type Microsoft.Compute/restorePointCollections \
  --query "[?starts_with(name, 'AzureBackup_${VM}_')].{name:name,resourceGroup:resourceGroup}" \
  -o table
```

**期待結果**:

- 1つ目は`false`、2つ目は何も表示されない
- 3つ目に`$VAULT`が表示されたら、論理的な削除の状態で残っている。保持期間が過ぎてから、もう一度確かめる
- 4つ目は何も表示されない。表示されたら削除3に戻り、名前が`AzureBackup_${VM}_`で始まることを確かめて削除する

`AzureBackupRG_japaneast_1`などのリソースグループ自体は残っていても課金されず、同じリージョンのほかのVMのバックアップと共有されます。この演習の片付けでは、リソースグループごと消さず、restore point collectionだけを消します。

最後に、演習用のSSH鍵を消します。

```bash
rm ~/.ssh/az104_lab ~/.ssh/az104_lab.pub
```

仮想ネットワークを初めて作ったサブスクリプションでは、`NetworkWatcherRG`が自動で作られることがあります。Network Watcher自体に料金はかかりません。

## 参考

- [AZ-104の学習ガイド](https://learn.microsoft.com/credentials/certifications/resources/study-guides/az-104)
- [データ収集ルールの構造](https://learn.microsoft.com/azure/azure-monitor/data-collection/data-collection-rule-structure)
- [ログ検索アラートルールを作成する](https://learn.microsoft.com/azure/azure-monitor/alerts/alerts-create-log-alert-rule)
- [拡張ポリシーでAzure VMをバックアップする](https://learn.microsoft.com/azure/backup/backup-azure-vms-enhanced-policy)
- [Azure VMのバックアップからファイルを回復する](https://learn.microsoft.com/azure/backup/backup-azure-restore-files-from-vm)
- [Azure CLIでVMを復元する](https://learn.microsoft.com/azure/backup/tutorial-restore-disk)
- [Instant Restoreの機能とスナップショットのストレージコスト](https://learn.microsoft.com/azure/backup/backup-instant-restore-capability)
- [論理的な削除による既定の保護](https://learn.microsoft.com/azure/backup/secure-by-default)
- [Recovery Servicesコンテナーを削除する](https://learn.microsoft.com/azure/backup/backup-azure-delete-vault)
