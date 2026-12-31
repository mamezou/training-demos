# config-remediation-lab

AWS Configで危険な設定を検出し、SSM Automationで修復するハンズオンです。SSHを全開放したセキュリティグループと、バージョニングが無効のS3バケットをわざと作ります。まず**手動で修復**して仕組みを確かめ、次に**自動修復**へ切り替えて、非準拠から準拠へ変わる過程を観察します。

教材・検証用の構成です。わざと危険にした設定を含むため、本番環境のアカウントでは実行しないでください。

所要時間の目安は60〜90分です。AWS Configが変更を記録して評価するまでの待ち時間で前後します。

> この教材は、実際のAWS環境へのデプロイを未実施です(2026年12月時点)。期待する結果は、AWSの公式ドキュメントなどの公開情報をもとに書いています。待ち時間と画面の表示は、環境によって異なることがあります。

## 学習目標

- AWS Configのレコーダー、ルール、修復設定の役割を説明できる
- マネージドルールで非準拠のリソースを検出し、結果を読み取れる
- SSM Automationのrunbookを使った修復を、手動と自動の両方で実行できる
- 自動修復の影響範囲を、ルールの対象とIAMロールの権限の両方で絞れる
- 既存のレコーダーがある環境で、その設定を変えずにルールを追加できる

## 構成

```mermaid
flowchart LR
  user["受講者"]
  subgraph aws["AWSアカウント(1リージョン)"]
    rec["Config レコーダー"]
    del["配信用S3バケット<br>DeliveryBucket"]
    rules["マネージドルール 2件"]
    ssm["SSM Automation<br>runbook 2件"]
    subgraph lab["わざと非準拠にしたリソース"]
      sg["LabSecurityGroup<br>SSHを全開放"]
      s3["LabBucket<br>バージョニング無効"]
    end
  end
  lab -- "設定の変更を記録" --> rec
  rec -- "履歴を配信" --> del
  rec -- "① 評価" --> rules
  user -- "② 手動修復を指示" --> rules
  rules -- "修復を起動(③ 自動修復では指示不要)" --> ssm
  ssm -- "修復" --> sg
  ssm -- "修復" --> s3
```

配置を含む構成図は[architecture.drawio](architecture.drawio)にあります。[draw.io](https://app.diagrams.net/)で開いてください。

| 検出対象 | マネージドルール | 修復に使うrunbook |
|---|---|---|
| `LabSecurityGroup`: TCP 22番を`0.0.0.0/0`に開放 | `INCOMING_SSH_DISABLED` | `SshRunbook`(自作)。全開放のSSHルールだけを取り除く |
| `LabBucket`: バージョニング無効 | `S3_BUCKET_VERSIONING_ENABLED` | `AWS-ConfigureS3BucketVersioning`(AWS提供) |

すべて[template.yaml](template.yaml)で作ります。安全のために、次のようにしています。

- **セキュリティグループは、どのインスタンスにもアタッチしません。** 専用のVPCに置き、VPCにはインターネットゲートウェイもインスタンスもありません。
- **S3バケットは公開しません。** ブロックパブリックアクセスは4項目とも有効です。
- **修復用のIAMロールが変更できるのは、ラボのリソースだけです。** ルールの対象が想定より広がっても、ほかのセキュリティグループやバケットは変更できません。

SSHの修復には、AWS提供の`AWS-DisablePublicAccessForSecurityGroup`もあります。ただし、RDPやIPv6のルールも取り除こうとするため、該当するルールがないとそのステップが失敗します。このラボでは結果をはっきり読み取れるように、対象のルールがなければ何もせず成功する短いrunbookを自作しています。取り除くのはポート22だけを指定したルールです。`0-65535`のような広い範囲のルールは対象外です。

## 課金の目安

2026年12月時点の目安です。最新の料金は[AWS Config](https://aws.amazon.com/config/pricing/)、[Systems Manager](https://aws.amazon.com/systems-manager/pricing/)、[S3](https://aws.amazon.com/s3/pricing/)の料金ページで確認してください。

| 対象 | 単価 | このラボでの見込み |
|---|---|---|
| AWS Configの設定項目の記録(継続的な記録) | 1件0.003 USD | ラボのリソースで10〜20件、0.03〜0.06 USD |
| AWS Configのルールの評価 | 1件0.001 USD | 20件程度、0.02 USD |
| SSM Automation | 1ステップ0.002 USD、スクリプトは1秒0.00003 USD | 4回程度、0.01 USD |
| S3の保存とリクエスト | 使った量 | 0.01 USD未満 |
| VPC、セキュリティグループ、IAM、CloudFormation | 無料 | 0 USD |

合計は**0.1 USD程度**です。ただし、レコーダーを新しく作ると、**そのリージョンにすでにあるセキュリティグループとS3バケットも、1つにつき1件以上記録されます。** 数が多いアカウントでは、手順1の方法で先に見積もってください。消し忘れると、その後の変更も記録されて課金が続きます。

## 前提条件

- 検証用のAWSアカウント。AWS Config、Systems Manager、IAM、EC2、S3、CloudFormationを操作できる管理者相当の権限があること
- Bashが使える環境。次のどちらか
  - AWS CloudShell
  - AWS CLI v2とGitが入った手元のPC(検証用アカウントの認証を設定済み)

## 手順

コマンドは、すべて同じターミナルで実行してください。途中で開き直したら、手順1の`cd`と`export`、手順4の変数の設定、手順5の関数の定義を実行し直します。

### 1. クローンしてログインを確かめる

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/aws/config-remediation-lab
export AWS_REGION=ap-northeast-1
export STACK=lab-config-remediation
export AWS_PAGER=""

aws sts get-caller-identity
```

表示されたアカウントが、検証用のものであることを確かめます。

レコーダーを新しく作る場合に、最初に記録される既存リソースの数を調べます。2つの数の合計に0.003 USDを掛けた金額が、課金の目安に加わります。

```bash
aws ec2 describe-security-groups --query "length(SecurityGroups)" --output json
aws s3api list-buckets --region "$AWS_REGION" --bucket-region "$AWS_REGION" \
  --query "length(Buckets)" --output json
```

`--region`はリクエストの送信先、[`--bucket-region`](https://docs.aws.amazon.com/cli/latest/reference/s3api/list-buckets.html)は結果をそのリージョンのバケットに絞る条件です。`--region`だけでは、ほかのリージョンのバケットも数えてしまいます。

`--bucket-region`は2024年10月に追加されたオプションです。AWS CLI v2では[2.18.8での動作が報告されています](https://dev.classmethod.jp/articles/update-amazon-s3-listbuckets-api-filtering-region-bucket-name/)。`aws --version`がこれより古い場合や、`Unknown options: --bucket-region`と表示された場合は、代わりに全リージョンのバケットを数えます。

```bash
aws s3api list-buckets --query "length(Buckets)" --output json
```

この数は、使うリージョンのバケット数と同じか、それより多くなります。見積もりの上限として使い、そのまま手順2へ進んでかまいません。

### 2. 既存のレコーダーがあるかを調べる

AWS Configのレコーダー(ユーザーが管理するもの)と配信チャネルは、**1つのアカウントとリージョンに1つずつ**しか作れません。すでに使っている環境では、それを変更せずに利用します。

```bash
unset CREATE_RECORDER
if RECORDERS="$(aws configservice describe-configuration-recorders \
    --query 'ConfigurationRecorders[?servicePrincipal==`null`].name' --output text)" &&
  CHANNELS="$(aws configservice describe-delivery-channels \
    --query "DeliveryChannels[].name" --output text)"; then
  echo "レコーダー: ${RECORDERS:-なし} / 配信チャネル: ${CHANNELS:-なし}"
  if [ -z "$RECORDERS" ] && [ -z "$CHANNELS" ]; then
    CREATE_RECORDER=true
  elif [ -n "$RECORDERS" ] && [ -n "$CHANNELS" ]; then
    CREATE_RECORDER=false
  fi
  echo "CreateRecorder=${CREATE_RECORDER:-中断}"
else
  echo "CreateRecorder=中断(確認に失敗)"
fi
```

レコーダーには、ユーザーが管理するもののほかに、Security HubなどのAWSのサービスが作る「サービスにリンクされたレコーダー」があります。1つまでという制限はユーザーが管理するものに対するものなので、判定ではサービスにリンクされたものを除きます。見分けるのに使う`servicePrincipal`は、[リンク先のサービスを表す項目](https://docs.aws.amazon.com/config/latest/APIReference/API_ConfigurationRecorder.html)で、ユーザーが管理するレコーダーにはありません。

名前を指定しないときに返る範囲は、公式資料の間で説明が分かれています。[APIリファレンス](https://docs.aws.amazon.com/config/latest/APIReference/API_DescribeConfigurationRecorders.html)では「ユーザーが管理するレコーダー」、[開発者ガイド](https://docs.aws.amazon.com/config/latest/developerguide/configuration-recorder-view.html)では「すべてのレコーダー」です。上のコマンドは、どちらの場合も同じ判定になるように絞り込んでいます。実際の環境での確認は未実施です。判定が誤って`true`になっても、上限エラーでデプロイが失敗するだけで、既存のレコーダーは変更されません。

| 表示 | 意味 | 次にすること |
|---|---|---|
| `CreateRecorder=true` | どちらもない | 手順3へ進む。レコーダー、配信チャネル、配信用バケットも作る |
| `CreateRecorder=false` | どちらもある | 下の「既存のレコーダーを使う場合」を確かめる |
| `CreateRecorder=中断` | 片方だけある | 設定が途中か、消し残しがある。ほかの利用者のものかもしれないので消さず、別のリージョンを使う |
| `CreateRecorder=中断(確認に失敗)` | 権限か認証の問題 | 直してからこの手順をやり直す |

#### 既存のレコーダーを使う場合

`CreateRecorder=false`のときだけ実行します。読み取りだけのコマンドです。上の判定で見つかったレコーダーだけを表示します。

```bash
aws configservice describe-configuration-recorder-status --configuration-recorder-names "$RECORDERS" \
  --query "ConfigurationRecordersStatus[].{name:name,recording:recording,lastStatus:lastStatus}" --output table
aws configservice describe-configuration-recorders --configuration-recorder-names "$RECORDERS" \
  --query "ConfigurationRecorders[].{name:name,group:recordingGroup,mode:recordingMode}" --output json
```

次の3つをすべて満たすときだけ、手順3へ進みます。

| 確認すること | 進んでよい状態 |
|---|---|
| 記録中か | `recording`が`True` |
| 2種類のリソースを記録しているか | `allSupported`が`true`。または`resourceTypes`に`AWS::EC2::SecurityGroup`と`AWS::S3::Bucket`の両方がある。除外の設定(`exclusionByResourceTypes`)には、どちらも入っていない |
| 継続的な記録か | この2種類の`recordingFrequency`が`CONTINUOUS`(`DAILY`だと変化が見えるまで最大1日かかる) |

満たさない場合も、**既存のレコーダーの設定は変えないでください。** ほかの監査や組織の統制に影響します。レコーダーのない別のリージョンを`AWS_REGION`に設定し、この手順をやり直します。

### 3. デプロイする

どちらの場合も同じコマンドです。手順2の判定結果が`CreateRecorder`に入ります。

```bash
aws cloudformation validate-template --template-body file://template.yaml > /dev/null && echo OK
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides CreateRecorder="${CREATE_RECORDER:?手順2の判定をやり直してください}"
```

`OK`と`Successfully created/updated stack`が表示されたら完了です。`CreateRecorder`には既定値がないので、判定を飛ばすとデプロイは始まりません。

この時点の修復は手動(`RemediationMode=manual`)です。検出されても、勝手には修復されません。

### 4. 作られたものを確かめる

以降の手順で使う値を変数に入れます。

```bash
output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --output text \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue"
}
SG_ID="$(output SecurityGroupId)"
LAB_BUCKET="$(output LabBucketName)"
SSH_RULE="$(output SshRuleName)"
VERSIONING_RULE="$(output VersioningRuleName)"
printf '%s\n' "$SG_ID" "$LAB_BUCKET" "$SSH_RULE" "$VERSIONING_RULE"
```

4行とも値が表示されることを確かめます。次に、危険な設定が実際に入っていることと、アタッチ先がないことを見ます。

```bash
show_settings() {
  aws ec2 describe-security-groups --group-ids "$SG_ID" --output json \
    --query "SecurityGroups[0].IpPermissions[].{from:FromPort,to:ToPort,cidr:IpRanges[].CidrIp}"
  echo "versioning: $(aws s3api get-bucket-versioning --bucket "$LAB_BUCKET" --query Status --output text)"
}
show_settings
aws ec2 describe-network-interfaces --filters "Name=group-id,Values=$SG_ID" \
  --query "length(NetworkInterfaces)" --output json
```

ポート22と`0.0.0.0/0`、`versioning: None`、最後に`0`が表示されます。`None`は、バージョニングを一度も有効にしていない状態です。

`show_settings`は、受信ルールをプロトコルとポートの組ごとに1件ずつ表示します。このラボで使う許可元はIPv4だけなので、`cidr`にはIPv4のアドレス範囲だけを出しています。IPv6やプレフィックスリストだけを許可するルールを自分で足した場合は、`cidr`が空の1件として表示されます。`[]`になるのは、許可元の種類によらず、受信ルールが1件もないときだけです。

### 5. 非準拠を検出する

2つのルールの評価結果を表示する関数を作り、実行します。

```bash
show_compliance() {
  local rule
  for rule in "$SSH_RULE" "$VERSIONING_RULE"; do
    aws configservice get-compliance-details-by-config-rule --config-rule-name "$rule" --output text \
      --query "EvaluationResults[].[EvaluationResultIdentifier.EvaluationResultQualifier.ConfigRuleName,EvaluationResultIdentifier.EvaluationResultQualifier.ResourceId,ComplianceType]"
  done
}
show_compliance
```

期待する結果は次の2行です。

| ルール | リソース | 結果 |
|---|---|---|
| `lab-config-remediation-ssh` | `SG_ID`の値 | `NON_COMPLIANT` |
| `lab-config-remediation-versioning` | `LAB_BUCKET`の値 | `NON_COMPLIANT` |

何も表示されなければ、1〜2分おきに`show_compliance`を実行してください。レコーダーを作った直後は、既存リソースの記録が終わるまで10分ほどかかることがあります。

画面で見る場合は、AWS Configのコンソールで「ルール」を開き、ルール名を選びます。「対象範囲内のリソース」に同じ結果が表示されます。

### 6. 手動で修復する

修復を始める前に、ルールに結び付いた修復設定を見ます。

```bash
show_remediation() {
  aws configservice describe-remediation-configurations \
    --config-rule-names "$SSH_RULE" "$VERSIONING_RULE" --output table \
    --query "RemediationConfigurations[].{rule:ConfigRuleName,runbook:TargetId,automatic:Automatic}"
}
show_remediation
```

`automatic`が2件とも`False`です。対象のリソースを指定して、修復を始めます。

```bash
aws configservice start-remediation-execution --config-rule-name "$SSH_RULE" \
  --resource-keys "resourceType=AWS::EC2::SecurityGroup,resourceId=$SG_ID"
aws configservice start-remediation-execution --config-rule-name "$VERSIONING_RULE" \
  --resource-keys "resourceType=AWS::S3::Bucket,resourceId=$LAB_BUCKET"
```

`FailedItems`が空なら受け付けられています。画面で行う場合は、ルールの詳細でリソースを選び、「修復」を押します。

実行の状態を見ます。

```bash
show_execution() {
  local rule
  for rule in "$SSH_RULE" "$VERSIONING_RULE"; do
    aws configservice describe-remediation-execution-status --config-rule-name "$rule" --output table \
      --query "RemediationExecutionStatuses[].{resource:ResourceKey.resourceId,state:State,started:InvocationTime}"
  done
}
show_execution
```

`state`が`QUEUED`、`IN_PROGRESS`を経て、2件とも`SUCCEEDED`になります。

### 7. 準拠に変わったことを確かめる

まず、実際の設定を見ます。

```bash
show_settings
```

SSHのルールがなくなって`[]`になり、`versioning: Enabled`と表示されます。次に、AWS Configの評価を見ます。

```bash
show_compliance
```

2件とも`COMPLIANT`になります。**設定が直ってから評価が変わるまでには数分の差があります。** AWS Configが変更を記録し、それをきっかけに評価し直すためです。`NON_COMPLIANT`のままなら、1〜2分おきに実行してください。

ここまでの流れは「変更 → 記録 → 評価 → 修復 → 変更 → 記録 → 評価」です。このうち、人が行ったのは修復の指示だけです。次の手順では、この部分をAWS Configに任せます。

### 8. 自動修復へ切り替える

**切り替える前に、手順7の`show_compliance`にラボの2つのリソースだけが表示されていたことを確かめます。** ほかのリソースが表示された場合は、切り替えずに[削除](#削除)へ進んでください。修復用ロールの権限を絞ってあるので変更はされませんが、失敗する修復が繰り返されます。

次に、手順3のデプロイが成功していることを確かめます。

```bash
aws cloudformation describe-stacks --stack-name "$STACK" --output json \
  --query "Stacks[0].{status:StackStatus,parameters:Parameters[].[ParameterKey,ParameterValue]}"
```

`status`が`CREATE_COMPLETE`か`UPDATE_COMPLETE`で、`CreateRecorder`が手順2の判定結果と同じなら、切り替えます。スタックが見つからない場合や、`ROLLBACK_COMPLETE`の場合は、ここから先へ進まず、[トラブルシュート](#デプロイ)を見て手順3を成功させてください。

```bash
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides RemediationMode=automatic
show_remediation
```

`automatic`が2件とも`True`に変わります。

`CreateRecorder`を指定していないのは、書き忘れではありません。`aws cloudformation deploy`で既存のスタックを更新するとき、指定しなかったパラメータには[スタックの現在の値が使われます](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/deploy.html)。そのため、手順3の値が引き継がれます。スタックがまだない場合は引き継ぐ値がなく、既定値もないので、このコマンドは失敗します。

自動修復は最大3回まで試みます。300秒の間に3回失敗したリソースは、AWS Configが自動修復の対象から外します。

### 9. もう一度危険な設定にして、自動修復を観察する

誰かが誤って設定を戻した、という想定です。スタックは使わず、直接変更します。

```bash
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --protocol tcp --port 22 --cidr 0.0.0.0/0
aws s3api put-bucket-versioning --bucket "$LAB_BUCKET" --versioning-configuration Status=Suspended
date
show_settings
```

ポート22の開放と`versioning: Suspended`が表示されます。ここから先は**修復の指示をしません**。30秒おきに最大15分、変化を見ます。

```bash
for _ in $(seq 30); do
  date +%T
  show_compliance
  show_settings
  sleep 30
done
```

次の順に変わります。2つのリソースが両方とも最後の段階になったら、15分を待たずに`Ctrl+C`で止めてください。

| 段階 | 評価 | 実際の設定 |
|---|---|---|
| 変更の直後 | `COMPLIANT`(まだ記録されていない) | 危険 |
| 記録と評価が済む | `NON_COMPLIANT` | 危険 |
| 自動修復が終わる | `NON_COMPLIANT`(まだ記録されていない) | 安全 |
| もう一度評価される | `COMPLIANT` | 安全 |

修復が速いと、途中の段階が表示されないことがあります。

**表示が止まってプロンプトに戻ったら**(`Ctrl+C`で止めた場合も、15分たって終わった場合も)、同じターミナルで次のコマンドを実行します。自動修復が動いたことを、実行の記録で確かめるためです。

```bash
show_execution
```

`started`が、危険な設定に戻した時刻より後で、`state`が`SUCCEEDED`になっていれば、指示なしで修復されています。まだ`QUEUED`か`IN_PROGRESS`なら、1〜2分後に`show_execution`をもう一度実行します。15分たっても`started`が古いままなら、[トラブルシュートの「修復」](#修復)を見てください。

最後に、セキュリティグループの設定がどう変わってきたかを履歴で見ます。

```bash
aws configservice get-resource-config-history --resource-type AWS::EC2::SecurityGroup \
  --resource-id "$SG_ID" --query "configurationItems[].[configurationItemCaptureTime,configurationItemStatus]" --output table
```

作成、手動修復、再開放、自動修復に対応する記録が、新しい順に並びます。

検出から修復までの間は、危険な設定が有効なままです。自動修復は予防の代わりにはなりません。変更そのものを防ぐには、IAMポリシーやSCPを組み合わせます。

## トラブルシュート

### デプロイ

| 症状 | 原因と対処 |
|---|---|
| `手順2の判定をやり直してください`と表示される | `CREATE_RECORDER`が空。手順2をやり直す。「中断」と表示された場合は、表のとおりに対処する |
| `MaxNumberOfConfigurationRecordersExceededException`などの上限エラーになる | レコーダーか配信チャネルがすでにある。既存のものは消さず、[削除](#削除)の手順でこのスタックだけを消し、手順2からやり直す |
| `NoAvailableConfigurationRecorder`になる | `CreateRecorder=false`なのに、このリージョンにレコーダーがない。`AWS_REGION`を確かめる |
| スタックが`ROLLBACK_COMPLETE`になり、`deploy`をやり直せない | 作成に失敗したスタックは更新できない。`aws cloudformation describe-stack-events --stack-name "$STACK"`で原因を確かめ、削除してから作り直す |
| `InsufficientCapabilities`と表示される | `--capabilities CAPABILITY_IAM`が抜けている |
| `AccessDenied`になる | 組織のポリシー(SCPなど)で、AWS Configや全開放のセキュリティグループが禁止されている可能性がある。制限は外さず、別の検証用アカウントを使う |

### 検出

| 症状 | 原因と対処 |
|---|---|
| `show_compliance`に何も表示されない | 記録と評価を10分ほど待つ。`aws configservice describe-configuration-recorder-status`で`recording`が`true`、`lastStatus`が`SUCCESS`かを確かめる。既存のレコーダーを使う場合は、手順2の3つの条件も見直す |
| 直したのに`NON_COMPLIANT`のまま | 記録を待つ。数分たっても変わらなければ、`aws configservice start-config-rules-evaluation --config-rule-names "$SSH_RULE" "$VERSIONING_RULE"`で評価を要求する |
| `lastStatus`が`FAILURE`になる | `describe-configuration-recorder-status`の`lastErrorMessage`を見る。配信の失敗なら、`aws configservice describe-delivery-channel-status`も確かめる |

### 修復

| 症状 | 原因と対処 |
|---|---|
| `state`が`FAILED`になる | Systems Managerのコンソールで「オートメーション」を開き、失敗した実行のステップを見る。CLIなら`aws ssm describe-automation-executions --max-results 10`で一覧を出し、`FailureMessage`を読む |
| 失敗の理由が`AccessDenied` | 修復用ロールの対象ではないリソースを修復しようとしている。`--resource-keys`の`resourceId`がラボのものかを確かめる |
| 自動修復が始まらない | `show_remediation`で`automatic`が`True`か、`show_compliance`が`NON_COMPLIANT`になったかを確かめる。`aws configservice describe-remediation-exceptions --config-rule-name "$SSH_RULE"`に表示されるリソースは、失敗が続いて対象から外されている |
| `authorize-security-group-ingress`が`InvalidPermission.Duplicate`になる | すでに全開放のルールがある。そのまま次へ進む |

## 削除

使い終わったら、必ず削除してください。残すと、設定が変わるたびに記録と評価の料金がかかります。

### 1. 対象を確かめる

ターミナルを開き直した場合も、ここから実行できます。別のリージョンで作った場合は、`AWS_REGION`を書き換えてください。

```bash
export AWS_REGION=ap-northeast-1
export STACK=lab-config-remediation
export AWS_PAGER=""
CREATE_RECORDER="$(aws cloudformation describe-stacks --stack-name "$STACK" --output text \
  --query "Stacks[0].Parameters[?ParameterKey=='CreateRecorder'].ParameterValue")"
LAB_BUCKET="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id LabBucket \
  --query StackResourceDetail.PhysicalResourceId --output text)"
echo "CreateRecorder=$CREATE_RECORDER / $LAB_BUCKET"
```

`CreateRecorder`が`true`か`false`で、バケット名が`lab-config-remediation`で始まることを確かめます。空なら、リージョンとスタック名を見直してください。

### 2. 記録を止めて、バケットを空にする

`CreateRecorder=true`のときは、このスタックで作ったレコーダーを止め、`DeliveryBucket`を空にします。先に止めるのは、空にした後で新しい履歴が届くのを防ぐためです。`false`のときは、**既存のレコーダーと配信先には触れません。**

```bash
case "$CREATE_RECORDER" in
true)
  RECORDER="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id ConfigRecorder \
    --query StackResourceDetail.PhysicalResourceId --output text)"
  DELIVERY_BUCKET="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id DeliveryBucket \
    --query StackResourceDetail.PhysicalResourceId --output text)"
  aws configservice stop-configuration-recorder --configuration-recorder-name "${RECORDER:?}"
  aws s3 rm "s3://${DELIVERY_BUCKET:?}" --recursive
  ;;
false) echo "既存のレコーダーを使っているので、何もしません" ;;
*) echo "中断: 対象の確認をやり直してください" ;;
esac
```

手順どおりなら、`LabBucket`には何も入っていません。次のコマンドで確かめます。

```bash
aws s3api list-object-versions --bucket "${LAB_BUCKET:?}" --query "[Versions,DeleteMarkers][]" --output json
```

`[]`か`null`なら空です。自分でファイルを置いた場合は、バージョニングが有効なので`aws s3 rm`だけでは古いバージョンが残ります。S3のコンソールで`LabBucket`のバケットを選び、「空にする」を実行して`LabBucket`を空にします。

### 3. スタックを削除する

```bash
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK" && echo "削除完了"
```

ルール、修復設定、runbook、修復用ロール、VPC、セキュリティグループ、`LabBucket`が消えます。`CreateRecorder=true`なら、レコーダー、配信チャネル、`DeliveryBucket`も消えます。

`DELETE_FAILED`になったら、残ったリソースと理由を確かめます。

```bash
aws cloudformation describe-stack-events --stack-name "$STACK" --output table \
  --query "StackEvents[?ResourceStatus=='DELETE_FAILED'].[LogicalResourceId,ResourceStatusReason]"
```

| 残ったリソース | 対処 |
|---|---|
| `DeliveryBucket` | 止める前の履歴が遅れて届いている。「記録を止めて、バケットを空にする」の`aws s3 rm`を、もう一度実行する |
| `LabBucket` | ファイルか古いバージョンが残っている。コンソールの「空にする」を使う |
| `SshRemediation`、`VersioningRemediation` | 修復の実行中は消せない。数分待つ |
| `LabSecurityGroup`、`LabVpc` | 手順にないリソースを、このVPCに作っている。取り除く |

原因を取り除いてから、もう一度`delete-stack`を実行します。

### 4. 残っていないことを確かめる

```bash
aws configservice describe-config-rules --config-rule-names "$STACK-ssh" "$STACK-versioning"
aws s3api head-bucket --bucket "$LAB_BUCKET"
aws configservice describe-configuration-recorder-status \
  --query "ConfigurationRecordersStatus[].{name:name,recording:recording}" --output table
```

| 対象 | 期待する結果 |
|---|---|
| ルール | `NoSuchConfigRuleException` |
| バケット | `404` |
| レコーダー(`CreateRecorder=true`) | ラボのレコーダーが表示されない |
| レコーダー(`CreateRecorder=false`) | 既存のレコーダーが、始める前と同じ名前で`recording`が`True`のまま |

### 5. スタックの外に残るもの

どれも、残しておいても料金はかかりません。

| 残るもの | 扱い |
|---|---|
| サービスにリンクされたロール`AWSServiceRoleForConfigRemediation` | 自動修復を初めて設定したときに作られる。ほかでも使われるので残してよい |
| SSM Automationの実行履歴 | 一定期間がたつと自動で消える |
| 既存のレコーダーが記録した、ラボのリソースの履歴 | `CreateRecorder=false`の場合だけ、既存の配信先に残る。監査の記録なので消さない |

## 改善の候補

| 候補 | 理由 |
|---|---|
| EventBridgeで非準拠を通知する | 修復されたことに気づき、原因となった操作を調べられる |
| CloudTrailと組み合わせる | 誰が危険な設定にしたかがわかる。[cloudtrail-s3-logging-lab](../cloudtrail-s3-logging-lab/)を参照 |
| 適合パックでルールをまとめる | 複数のアカウントに、同じルールと修復設定を配れる |

## 参考

- [restricted-ssh(INCOMING_SSH_DISABLED)](https://docs.aws.amazon.com/config/latest/developerguide/restricted-ssh.html)
- [s3-bucket-versioning-enabled](https://docs.aws.amazon.com/config/latest/developerguide/s3-bucket-versioning-enabled.html)
- [AWS-ConfigureS3BucketVersioning](https://docs.aws.amazon.com/systems-manager-automation-runbooks/latest/userguide/automation-aws-configures3bucketversioning.html)
- [AWS-DisablePublicAccessForSecurityGroup](https://docs.aws.amazon.com/systems-manager-automation-runbooks/latest/userguide/automation-aws-disablepublicaccessforsecuritygroup.html)
- [修復設定のAPIリファレンス](https://docs.aws.amazon.com/config/latest/APIReference/API_RemediationConfiguration.html)
- [AWS Configに割り当てるIAMロールの権限](https://docs.aws.amazon.com/config/latest/developerguide/iamrole-permissions.html)
- [SSM Automationの無料利用枠の終了](https://aws.amazon.com/about-aws/whats-new/2025/08/aws-systems-manager-automation-enhances-runbook)
