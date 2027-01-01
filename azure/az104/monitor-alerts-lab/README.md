# monitor-alerts-lab

Log Analyticsワークスペース、Azure Monitor エージェント(AMA)、データ収集ルール(DCR)、メトリックアラート、ログアラート、アクショングループを、Bicepで作って動かす自習用ハンズオンです。CPUに負荷をかけてメトリックアラートを発報させ、syslogにテストメッセージを書いてログアラートを発報させます。AZ-104の「Azureリソースの監視」の範囲を、設定の確認から通知の受け取りまで一通り練習します。

教材・検証用の構成です。NSGに受信規則を作らない代わりに、Run CommandでVMの中のスクリプトを実行します。可用性ゾーン、プライベートエンドポイント、本番用のしきい値設計などは省いているため、本番環境には使わないでください。

> このハンズオンのテンプレートと手順は、Bicepの構文とファイル同士の整合を確かめています。Azureへの実際のデプロイは行っていません。画面の名称、待ち時間、出力は、実際と異なることがあります。

所要時間の目安は90〜120分です。ログの取り込みとアラートの評価を待つ時間を含みます。

## 学習目標

- Azure Monitor エージェントとデータ収集ルールの役割を説明し、VMに正しく関連付けられていることを確認する
- ホスト側のプラットフォームメトリックを使うメトリックアラートと、ワークスペースのログをKQLで評価するログアラートを使い分ける
- 評価の頻度、時間窓、しきい値、重大度、自動解決の意味を読み取る
- アクショングループでメール通知を受け取り、アラートの状態が「発生」から「解決済み」に変わることを確認する
- Log AnalyticsワークスペースでHeartbeat、Perf、SyslogをKQLで調べる
- 監視基盤を課金が残らないように確実に削除する

## 構成図

構成図は[architecture.drawio](architecture.drawio)です。[draw.io](https://app.diagrams.net/)で開けます。PNGが必要な場合は、draw.ioで開いて手元にエクスポートしてください。リポジトリにはテキスト形式で管理できる元データだけを置いています。

`<prefix>`の既定値は`az104alert`です。以降の手順に出るリソース名は既定値の例なので、`prefix`を変えた場合は読み替えてください。

| 要素 | 名前 | 内容 |
|---|---|---|
| VM | `vm-<prefix>` | Ubuntu 24.04、既定のサイズは`Standard_B2s`、トラステッド起動。NICは`nic-<prefix>`、OSディスクは`osdisk-<prefix>` |
| 仮想ネットワーク | `vnet-<prefix>` | サブネットは`snet-vm`。`defaultOutboundAccess: false`なので、パブリックIPのないVMはインターネットに出られない |
| NSG | `nsg-<prefix>` | 受信規則を追加しない。インターネットからの受信は既定の規則で拒否される |
| パブリックIP | `pip-<prefix>` | VMからの送信に使う。SSHなどの受信には使わない |
| Log Analyticsワークスペース | `log-<prefix>` | 保持は30日。取り込みの上限は1日1 GB |
| データ収集ルール | `dcr-<prefix>` | CPU・メモリ・ディスクのパフォーマンスカウンターを60秒ごとに、syslogをWarning以上だけ集める |
| DCRの関連付け | `dcra-<prefix>` | VMとDCRを結び付ける。エージェントの導入だけではログ収集は始まらない |
| Azure Monitor エージェント | `AzureMonitorLinuxAgent` | VM拡張機能として入り、DCRの設定に従ってデータを送る |
| メトリックアラート | `alert-<prefix>-cpu-high` | `Percentage CPU`の5分間の平均が30%を超えたことを1分ごとに評価する。重大度2。短時間の演習で確実に発報させるため、しきい値を低くしている |
| ログアラート | `alert-<prefix>-test-log` | `AZ104_LOG_ALERT_TEST`を含むsyslogが1件以上あることを5分ごとに評価する。時間窓は30分、重大度1 |
| アクショングループ | `ag-<prefix>` | メールで通知する |

VMの中には、[cloud-init.yaml](cloud-init.yaml)で次のものを置きます。

- `/usr/local/sbin/lab-cpu-load`: すべてのvCPUに、既定で12分間負荷をかける
- `/usr/local/sbin/lab-log-test`: `AZ104_LOG_ALERT_TEST`を含むエラーをsyslogに書く

SSHではログインしません。SSH公開鍵は、パスワード認証を無効にしたLinux VMを作るために必要なだけです。VMの中での操作は、AzureのRun Commandで行います。Run CommandとAMAは、VMからAzureのパブリックエンドポイントへの送信が必要なため、この構成では送信の経路としてパブリックIPを付けています。

## 前提条件

- Azureサブスクリプション(従量課金)
- サブスクリプションの`共同作成者`以上の権限
- 通知を受け取れるメールアドレス
- Azure Cloud Shell(Bash)、または次が入った手元のPC
  - Azure CLIとBicep
  - Git
  - OpenSSH(`ssh-keygen`)

このハンズオンでは、VMにSSHで入らず、Azure CLIとポータルだけで進めます。Cloud Shellを使う場合は、セッションが切れると変数が消えます。切れたときは、手順2と手順4の変数の設定をやり直してください。

### 課金の目安

金額は参考値(USD)です。リージョン、通貨、契約、時期で変わります。始める前に、公式の料金ページと料金計算ツールで確かめてください。

| リソース | 課金の単位 | 目安と確認先 |
|---|---|---|
| VM `Standard_B2s`(Linux) | 起動している時間 | 約0.054ドル/時間。停止(割り当て解除)していない間は課金される。[Linux VMの料金](https://azure.microsoft.com/pricing/details/virtual-machines/linux/) |
| OSディスク(Standard SSD、30 GiB) | ディスクごとの月額 | VMを停止しても課金される。数時間なら数セント程度。[マネージドディスクの料金](https://azure.microsoft.com/pricing/details/managed-disks/) |
| パブリックIP(Standard) | 時間 | 約0.005ドル/時間。[IPアドレスの料金](https://azure.microsoft.com/pricing/details/ip-addresses/) |
| Log Analytics | 取り込んだデータ量と保持 | この演習は数MB程度の少量。取り込み上限は1日1 GB。[Azure Monitorの料金](https://azure.microsoft.com/pricing/details/monitor/) |
| メトリックアラート・ログアラート | ルールの数と評価の頻度 | 2本を数時間だけ使う構成。無料枠や最小課金単位は契約で変わる。[Azure Monitorの料金](https://azure.microsoft.com/pricing/details/monitor/) |

VM、パブリックIP、ディスクを合わせると、目安は1時間あたり約0.06ドル、1日つけたままにすると約1.4ドルです。監視データとアラートの料金は別にかかります。終わったら[削除](#削除)まで行ってください。

## 構築手順

以降のコマンドは、同じBashのセッションで実行します。`<...>`の部分だけを自分の値に置き換えてください。

### 1. クローンしてサインインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/monitor-alerts-lab
```

手元のPCで実行するときだけ、サインインします。Azure Cloud Shellでは`az login`は不要です。

```bash
az login
az account set --subscription "<使うサブスクリプションの名前>"
az account show --query name -o tsv
```

**期待結果**: 最後のコマンドで、使うサブスクリプションの名前が表示される。

### 2. SSH鍵と変数を用意する

秘密鍵はリポジトリの外に作ります。メールアドレスはファイルに書かず、変数で渡します。

```bash
SSH_KEY=~/.ssh/az104_monitor_alerts
[ -f "$SSH_KEY" ] || ssh-keygen -t rsa -b 4096 -f "$SSH_KEY" -N "" -C az104-monitor-alerts

RG=rg-az104-monitor-alerts
LOCATION=japaneast
read -rp "通知を受け取るメールアドレス: " ALERT_EMAIL
```

リソースプロバイダーを登録します。登録済みなら、何も変わりません。

```bash
for p in Microsoft.Compute Microsoft.Network Microsoft.Insights Microsoft.OperationalInsights; do
  az provider register --namespace "$p" --wait
done
```

**期待結果**: プロバイダーの登録がエラーなく終わる。

### 3. Bicepでデプロイする

専用のリソースグループを新しく作ります。最後にリソースグループごと削除するので、既存のものは使わないでください。

```bash
az group create -n "$RG" -l "$LOCATION" -o table
```

まず`what-if`で、何が作られるかを確かめます。

```bash
az deployment group what-if -g "$RG" -n monitor-alerts -f main.bicep \
  -p sshPublicKey="$(cat "$SSH_KEY.pub")" \
     alertEmail="$ALERT_EMAIL"
```

問題がなければデプロイします。

```bash
az deployment group create -g "$RG" -n monitor-alerts -f main.bicep \
  -p sshPublicKey="$(cat "$SSH_KEY.pub")" \
     alertEmail="$ALERT_EMAIL" \
  --query properties.provisioningState -o tsv
```

変えられるパラメーターは次のとおりです。JSON形式の例は[main.parameters.example.json](main.parameters.example.json)にあります。メールアドレスをファイルに残したくない場合は、この手順のように`-p`で渡してください。

| パラメーター | 既定値 | 内容 |
|---|---|---|
| `location` | リソースグループのリージョン | リソースを作るリージョン |
| `prefix` | `az104alert` | リソース名に付ける文字列(英小文字と数字で3〜12文字) |
| `vmSize` | `Standard_B2s` | VMのサイズ |
| `adminUsername` | `labuser` | VMの管理者ユーザー名。Run Commandだけで進めるためログインには使わない |
| `sshPublicKey` | なし(必須) | SSH公開鍵。パスワード認証を無効にしたVMの作成に必要 |
| `alertEmail` | なし(必須) | 通知先のメールアドレス |

**期待結果**: `Succeeded`と表示される。アクショングループに追加されたことを知らせるメールが届く。

### 4. 出力を変数に入れ、Run Commandの関数を定義する

```bash
out() { az deployment group show -g "$RG" -n monitor-alerts --query "properties.outputs.$1.value" -o tsv; }

VM=$(out vmName)
WORKSPACE=$(out workspaceName)
DCR=$(out dataCollectionRuleName)
AG=$(out actionGroupName)
CPU_ALERT=$(out cpuAlertName)
LOG_ALERT=$(out logAlertName)
PUBLIC_IP=$(out publicIpAddress)

runvm() {
  az vm run-command invoke -g "$RG" -n "$VM" \
    --command-id RunShellScript --scripts "$1" \
    --query "value[0].message" -o tsv
}

printf 'VM=%s\nWorkspace=%s\nDCR=%s\nPublic IP=%s\n' "$VM" "$WORKSPACE" "$DCR" "$PUBLIC_IP"
```

`runvm`は、VMの中でコマンドを実行して出力だけを返す関数です。SSHではなくAzureのRun Commandを使います。

cloud-initが終わり、演習用スクリプトがあることを確かめます。

```bash
runvm 'cloud-init status --wait; ls -l /usr/local/sbin/lab-cpu-load /usr/local/sbin/lab-log-test'
```

**期待結果**: `status: done`と、2つのスクリプトが表示される。

### 5. 監視設定を確認する

エージェントとDCRの関連付けを確かめます。

```bash
az vm extension show -g "$RG" --vm-name "$VM" -n AzureMonitorLinuxAgent \
  --query "{state:provisioningState,version:typeHandlerVersion}" -o jsonc

VM_ID=$(az vm show -g "$RG" -n "$VM" --query id -o tsv)
az monitor data-collection rule association list --resource "$VM_ID" -o table
```

**期待結果**: エージェントの`state`が`Succeeded`。関連付けの一覧に`dcra-az104alert`が表示される。`prefix`を変えた場合は、その値を含む名前になる。

DCR、アラートルール、アクショングループの設定を読み取ります。

```bash
az monitor data-collection rule show -g "$RG" -n "$DCR" \
  --query "{perf:dataSources.performanceCounters,syslog:dataSources.syslog,dataFlows:dataFlows}" \
  -o jsonc

az monitor metrics alert show -g "$RG" -n "$CPU_ALERT" \
  --query "{enabled:enabled,severity:severity,evaluationFrequency:evaluationFrequency,windowSize:windowSize,threshold:criteria.allOf[0].threshold}" \
  -o jsonc

az monitor scheduled-query show -g "$RG" -n "$LOG_ALERT" \
  --query "{enabled:enabled,severity:severity,evaluationFrequency:evaluationFrequency,windowSize:windowSize,query:criteria.allOf[0].query}" \
  -o jsonc

az monitor action-group show -g "$RG" -n "$AG" \
  --query "{enabled:enabled,emailReceivers:emailReceivers[].{name:name,status:status}}" \
  -o jsonc
```

読み取るポイントは次のとおりです。

- `evaluationFrequency`は、ルールを何秒または何分ごとに評価するか
- `windowSize`は、評価に使う過去のデータの幅
- メトリックアラートの`threshold`は30。演習で待ち時間を短くするための値で、本番では通常の負荷を調べてから決める
- ログアラートの`query`は、対象VMの`_ResourceId`と`AZ104_LOG_ALERT_TEST`の両方に絞っている
- アクショングループは通知先をまとめるもので、ログを集めるものではない

## 監視データの到着確認

### 6. Heartbeatとパフォーマンスデータを確認する

デプロイから10分ほど待ちます。Azureポータルで`log-az104alert`を開き、[ログ]をKQLモードにして、次のクエリを実行します。`prefix`を変えた場合は、表示名も変わります。

```kusto
Heartbeat
| where TimeGenerated > ago(30m)
| summarize Beats = count(), LastBeat = max(TimeGenerated) by Computer
```

**期待結果**: `vm-az104alert`の行が表示され、`LastBeat`が数分以内になっている。

続けて、パフォーマンスデータを確かめます。

```kusto
Perf
| where TimeGenerated > ago(30m)
| where CounterName == "% Processor Time"
| summarize AverageCpu = avg(CounterValue) by Computer, bin(TimeGenerated, 1m)
| order by TimeGenerated desc
```

**期待結果**: `vm-az104alert`の行が複数表示される。ここでの値はゲストOSから送られるパフォーマンスカウンターで、後で使うプラットフォームメトリック`Percentage CPU`とは収集の経路が違います。

### 7. テスト用のsyslogを書く

次のコマンドで、VMの中の`lab-log-test`を実行します。

```bash
runvm '/usr/local/sbin/lab-log-test'
```

**期待結果**: `AZ104_LOG_ALERT_TEST fired_at=...`というメッセージが表示される。

ログがワークスペースに届くまで、5〜15分待ちます。ポータルの[ログ]で次のクエリを実行します。

```kusto
Syslog
| where TimeGenerated > ago(30m)
| where SyslogMessage contains "AZ104_LOG_ALERT_TEST"
| project TimeGenerated, Computer, Facility, SeverityLevel, SyslogMessage
| order by TimeGenerated desc
```

**期待結果**: `Computer`が`vm-az104alert`、`SeverityLevel`が`err`の行が1件表示される。

## アラート発報の確認

### 8. ログアラートの発報を確認する

手順7で書いたテストメッセージは、そのままログアラートの条件を満たします。ログの取り込みと5分ごとの評価を合わせて、テストメッセージを書いてから10〜20分待ちます。

次の3か所を見ます。

1. ポータルの[モニター] > [アラート]で、`alert-az104alert-test-log`が重大度1、アラートの状態[発生]で表示される
2. アラートを開き、評価に使われたクエリと時間窓を確かめる
3. 件名にルール名を含むメールが届く

ログアラートは、時間窓の中に一致するログがなくなると自動で解決されます。今回の時間窓は30分なので、追加のテストメッセージを書かなければ、しばらく後に状態が[解決済み]に変わります。

ポータルの[アラート]には、アラートの状態(発生・解決済み)とは別に、担当者が変えるユーザー応答(新規・確認済み・終了)があります。ユーザー応答を[確認済み]に変えても、監視データにもとづくアラートの状態は変わらないことを確かめてください。

### 9. メトリックアラートの発報を確認する

VMのすべてのvCPUに12分間負荷をかけます。Run Commandから`systemd-run`で始めるので、コマンド自体はすぐに終わります。

```bash
runvm 'systemd-run --collect --unit=lab-cpu-load /usr/local/sbin/lab-cpu-load 12m; sleep 1; systemctl is-active lab-cpu-load'
```

**期待結果**: `active`が表示される。

負荷が掛かっている間に、ポータルの`vm-az104alert` > [監視] > [メトリック]を開きます。メトリックに`Percentage CPU`、集計に`平均`、期間に過去30分を選ぶと、CPU使用率が上がっていることをグラフで見られます。

**アラート発報の確認**: 5〜10分待ち、次の3か所を見ます。

1. `Percentage CPU`の5分間の平均が30%を超えている
2. ポータルの[モニター] > [アラート]に、`alert-az104alert-cpu-high`が重大度2、アラートの状態[発生]で表示される
3. 件名にルール名を含むメールが届く

負荷を止めます。

```bash
runvm 'systemctl stop lab-cpu-load; systemctl is-active lab-cpu-load || true'
```

**期待結果**: `inactive`または`failed`が表示される。止めてから5〜10分ほどで、アラートの状態が[解決済み]になり、解決のメールが届く。

メトリックアラートとログアラートを見比べ、次の違いを確認してください。

| 観点 | メトリックアラート | ログアラート |
|---|---|---|
| 対象のデータ | 数値の時系列。ここではプラットフォームメトリック | Log Analyticsワークスペースのテーブル |
| 条件の書き方 | メトリック名、集計、しきい値 | KQLのクエリ |
| 向いているもの | CPUやディスクなど、数値のしきい値超過 | 特定のエラーメッセージ、複数条件、件数の異常 |
| 今回の評価間隔 | 1分 | 5分 |

## 理解度確認問題

AZ-104の出題形式に合わせた自作の問題です。答えは1つですが、「2つ選ぶ」とある問題は2つ選びます。

### 問1

Linux VMのsyslogをLog Analyticsワークスペースに集めます。必要なものを2つ選んでください。

- A. Azure Monitor エージェント
- B. VMに関連付けたデータ収集ルール
- C. アクショングループ
- D. メトリックアラート

<details>
<summary>正解と解説</summary>

**正解: A、B**

- A: ゲストOSのログを読み取って送る。
- B: 何を集めてどこへ送るかを決める。エージェントだけでは収集が始まらない。
- C(誤り): アラートが発生したときの通知先で、ログの収集には関係しない。
- D(誤り): メトリックを評価する仕組みで、syslogの収集経路ではない。

</details>

### 問2

VMのCPU使用率が5分間の平均でしきい値を超えたことを、できるだけ早く通知します。ゲストOSには何も導入しません。何を使いますか。

- A. ログアラート
- B. メトリックアラート
- C. アクティビティログアラート
- D. サービス正常性アラート

<details>
<summary>正解と解説</summary>

**正解: B**

- B: `Percentage CPU`はホスト側で集まるプラットフォームメトリックなので、エージェントなしで評価できる。
- A(誤り): ログをワークスペースに集める必要があり、取り込みの分だけ遅れる。
- C(誤り): VMの作成や停止など、リソースへの操作を対象にする。CPU使用率は扱わない。
- D(誤り): Azureのサービス側の障害や計画メンテナンスを知らせる。個々のVMの負荷は扱わない。

</details>

### 問3

アラートが発生したことをメールで知らせたいだけのとき、通知先として設定するものはどれですか。

- A. データ収集ルール
- B. アクショングループ
- C. Log Analyticsワークスペース
- D. Azure Monitor エージェント

<details>
<summary>正解と解説</summary>

**正解: B**

- B: メール、Webhook、Logic Appsなどの通知や処理の宛先をまとめる。
- A(誤り): 何のデータをどこへ集めるかを決める。
- C(誤り): ログの保存と検索の場所で、通知先ではない。
- D(誤り): ゲストOSからデータを集めるソフトウェアで、通知先ではない。

</details>

### 問4

アラートのユーザー応答を[確認済み]にしました。アラートの状態はどうなりますか。

- A. 必ず[解決済み]になる
- B. 監視データがしきい値を下回るまで[発生]のままになる
- C. アラートルールが無効になる
- D. アクショングループが削除される

<details>
<summary>正解と解説</summary>

**正解: B**

- B: ユーザー応答は担当者の対応状況を表し、監視データにもとづくアラートの状態とは別。
- A(誤り): [確認済み]は解決を意味しない。
- C(誤り): ルールの有効・無効は変わらない。
- D(誤り): 通知先も変わらない。

</details>

## トラブルシュート

変数が見つからないエラーになったときは、Cloud Shellのセッションが切れています。手順2と手順4をやり直してください。

### 1. デプロイが`SkuNotAvailable`やクォータの超過で失敗する

`az vm list-skus -l "$LOCATION" --size Standard_B2 -o table`で、制限のないサイズを探します。手順3のコマンドの`-p`に`vmSize=<選んだサイズ>`を足して、もう一度実行します。第2世代とトラステッド起動に対応した、x64のサイズを選んでください。

### 2. Azure Monitor エージェントの`provisioningState`が`Succeeded`にならない

次の順に確かめます。

1. `az vm get-instance-view -g "$RG" -n "$VM" --query 'instanceView.statuses[].displayStatus'`で、VMが起動しているか
2. `az vm extension show -g "$RG" --vm-name "$VM" -n AzureMonitorLinuxAgent -o json`の`instanceView`に書かれたエラー
3. NSG、ルート、Azure Firewallなどが、VMからAzureへのHTTPS(443)の送信を止めていないか

### 3. HeartbeatやPerfが0件のままになる

次の順に確かめます。

1. デプロイから10分以上待ったか
2. トラブルシュート2で、エージェントが`Succeeded`になっているか
3. 手順5のコマンドで、DCRの関連付けが表示されるか
4. ワークスペースの1日の取り込み上限(1 GB)に達していないか

エージェントを入れるだけでは、ログは集まりません。DCRと関連付けも必要です。

### 4. Run Commandが失敗する

このハンズオンではSSHを開けていないため、VMの中のコマンドは必ず`runvm '<コマンド>'`経由で実行してください。Run Command自体が失敗するときは、VMが起動していることと、VMからAzureへの送信を止めていないことを確かめます。

### 5. メトリックアラートが発生しない

まず、`runvm 'systemctl is-active lab-cpu-load'`が`active`かを確かめます。`inactive`なら手順9の`systemd-run`からやり直します。次に、ポータルの[メトリック]で`Percentage CPU`が30%を超えているかを見ます。超えていても、5分間の時間窓と1分ごとの評価があるため、発報まで数分かかります。10分以上待っても発生しなければ、`az monitor metrics alert show`で`enabled`が`true`かを確かめます。

### 6. ログアラートが発生しない

ポータルの[ログ]で、手順7の`Syslog`クエリが結果を返すかを確かめます。

- 結果がある: 取り込みの遅れと5分ごとの評価を合わせて、20分ほど待つ
- 結果がない: `runvm '/usr/local/sbin/lab-log-test'`をもう一度実行し、出力を確かめる。出力があればトラブルシュート3に進む

### 7. アラートは発生したのにメールが来ない

迷惑メールのフォルダーを確かめます。次に、ポータルで`ag-az104alert`を開き、メールの受信者が有効になっているかを見ます。アクショングループの[テスト]から、通知だけを試せます。メールアドレスを間違えたときは、アクショングループで受信者を直すか、正しいアドレスでデプロイし直します。

### 8. リソースグループの削除が失敗する

`az resource list -g "$RG" --query "[].{name:name, type:type}" -o table`で残っているものを確かめます。バックアップコンテナーのような保護状態はありませんが、ワークスペースの完全削除を飛ばした場合は[削除](#削除)の手順に戻ってください。削除ロックを自分で追加した場合だけ、先にロックを外してから同じ削除コマンドを実行してください。

## 削除

使い終わったら、必ず削除します。すべてのリソースが1つのリソースグループに入っています。ワークスペースの完全削除、リソースグループの削除、残存確認の順で進めます。

まず、削除する対象を確かめます。このハンズオンで作ったもの以外が表示されたら、削除を実行しないでください。

```bash
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
```

Log Analyticsワークスペースは、通常の削除だと名前が14日間残ります。演習用のログだけなので、復旧できない完全削除で確実に消します。次のコマンドは`$WORKSPACE`のデータを**すべて完全に削除**します。表示名が手順4のワークスペースと同じことを確かめてから実行してください。デプロイに失敗していてワークスペースが見つからない場合は、未作成なので次のリソースグループ削除に進んでください。

```bash
az monitor log-analytics workspace show -g "$RG" -n "$WORKSPACE" --query name -o tsv
az monitor log-analytics workspace delete -g "$RG" -n "$WORKSPACE" --force --yes
```

残りのリソースを、リソースグループごと削除します。5〜10分ほどかかり、終わるまでコマンドは戻りません。

```bash
az group delete -n "$RG" --yes
```

残っていないことを確かめます。

```bash
az group exists -n "$RG"
az resource list --tag lab=az104-monitor-alerts -o table
```

**期待結果**: 1つ目は`false`、2つ目は何も表示されない。ワークスペースは先に完全削除しているため、論理削除の名前も残りません。これで、VM・ディスク・パブリックIP・ワークスペース・DCR・アラートルール・アクショングループを含むすべてのリソースが削除されています。

`true`と表示されたときや、削除が失敗したときは、何が残っているかを確かめます。

```bash
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
az lock list -g "$RG" -o table
```

原因を直してから、`az group delete -n "$RG" --yes`をもう一度実行します。

最後に、演習用のSSH鍵を消します。

```bash
rm -f ~/.ssh/az104_monitor_alerts ~/.ssh/az104_monitor_alerts.pub
```

仮想ネットワークを初めて作ったサブスクリプションでは、Azureが`NetworkWatcherRG`リソースグループを自動で作ることがあります。Network Watcher自体に料金はかからず、ほかのリージョンや既存環境と共用されることがあるため、このハンズオンの片付けでは機械的に削除しないでください。

## 参考

- [AZ-104の学習ガイド](https://learn.microsoft.com/credentials/certifications/resources/study-guides/az-104)
- [Azure Monitor エージェントの概要](https://learn.microsoft.com/azure/azure-monitor/agents/azure-monitor-agent-overview)
- [データ収集ルールの構造](https://learn.microsoft.com/azure/azure-monitor/data-collection/data-collection-rule-structure)
- [Azure Monitorでメトリックアラートを作成、表示、管理する](https://learn.microsoft.com/azure/azure-monitor/alerts/alerts-metric)
- [ログ検索アラートルールを作成する](https://learn.microsoft.com/azure/azure-monitor/alerts/alerts-create-log-alert-rule)
- [アクショングループ](https://learn.microsoft.com/azure/azure-monitor/alerts/action-groups)
- [VMでRun Commandを使ってスクリプトを実行する](https://learn.microsoft.com/azure/virtual-machines/linux/run-command)
