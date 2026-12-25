# guardduty-lab

Amazon GuardDutyを自分のAWSアカウントで有効化し、S3 ProtectionとMalware Protection for EC2(GuardDuty-initiated malware scan)の設定を確認するハンズオンです。実害のないサンプル検出を作り、コンソールとAWS CLIで検索し、重要度・対象リソース・活動内容の読み方を確かめます。

所要時間の目安は30〜45分です。

> AWSの画面の名称、待ち時間、出力は、時期やリージョンによって異なることがあります。表示が手順と異なる場合は、[うまくいかないとき](#うまくいかないとき)を確認してください。

このハンズオンで学べること:

- GuardDutyの検出器をCloudFormationで有効化する方法
- S3 Protection(`S3_DATA_EVENTS`)とMalware Protection for EC2(`EBS_MALWARE_PROTECTION`)の有効状態の確認方法
- Finding type、重要度、対象リソース、発生時刻など、検出画面の見方
- 検出器を削除してGuardDutyを無効化する、確実な片付け方

## 構成

![GuardDutyハンズオンの構成図](architecture.svg)

編集元は[architecture.drawio](architecture.drawio)です。[draw.io](https://app.diagrams.net/)で開いてください。

CloudFormationテンプレート[guardduty-lab.yaml](guardduty-lab.yaml)が作るリソースは、GuardDutyの検出器だけです。S3バケット、EC2インスタンス、EBSボリューム、マルウェアは作りません。

| 構成要素 | この教材での役割 |
| --- | --- |
| GuardDuty検出器 | GuardDutyを有効化し、検出を生成・集約する |
| S3 Protection | アカウント内のS3バケットに対するCloudTrailのS3データイベントを分析する |
| Malware Protection for EC2 | EC2またはコンテナについて特定の不審な活動が検出されたとき、関連するEBSボリュームのレプリカをスキャンする |
| サンプル検出 | GuardDutyが用意する練習データ。実際の攻撃やマルウェアではない |

テンプレートでは、現在のGuardDuty APIで使われる`Features`で保護プランを設定します。非推奨の`DataSources`は使っていません。

GuardDutyを新しく有効化すると、対応しているリージョンでは、Runtime Monitoring以外の検出器レベルの保護プランが既定で有効になります。この教材で使わない`EKS_AUDIT_LOGS`、`RDS_LOGIN_EVENTS`、`LAMBDA_NETWORK_LOGS`、`RUNTIME_MONITORING`、`AI_PROTECTION`は`DISABLED`にし、分析対象と課金を必要な範囲に絞っています。

> [CreateDetectorのAPIリファレンス](https://docs.aws.amazon.com/guardduty/latest/APIReference/API_CreateDetector.html)では、機能を1つも指定しない場合、`RUNTIME_MONITORING`以外の任意機能は既定で有効になると説明されています。`AI_PROTECTION`はテンプレートで`DISABLED`にしていますが、`AI_ANALYST`は指定していないため、リージョンによっては有効と表示される可能性があります。どちらも既定値と対応リージョンは変わることがあるので、[手順3](#3-guarddutyと保護プランの状態を確認する)の一覧とコンソールで、実施するリージョンでの状態を確認してください。

Malware Protection for EC2は常時スキャンではありません。GuardDutyがスキャン開始の対象と定める検出が出たときに、EBSボリュームのレプリカをスキャンします。また、S3オブジェクトをアップロード時にスキャンするMalware Protection for S3とは別の機能です。この教材ではMalware Protection for S3は有効にしません。

## 課金の目安

GuardDutyは、分析したログ・イベント・ワークロード・データの量に応じた従量課金です。単価はリージョンと時期で変わるため、実施前に[Amazon GuardDutyの料金](https://aws.amazon.com/guardduty/pricing/)と[GuardDutyユーザーガイドの料金の説明](https://docs.aws.amazon.com/guardduty/latest/ug/guardduty-pricing.html)で現在の条件を確認してください。

目安は次のとおりです。

- そのリージョンで初めてGuardDutyを使うアカウントでは、30日間の無料試用の対象になります。既にGuardDutyを使ったことがあるアカウントでも、初めて有効化する保護プランには個別の無料試用が適用されることがあります。対象なら、この教材自体のGuardDuty料金は通常0円になります。
- 無料試用の対象外でも、ほかのワークロードがほとんどない研修用アカウントで1〜2時間試す程度なら、通常は数円〜数十円程度に収まる見込みです。ただし、アカウント内の既存ワークロード、CloudTrailイベント量、S3データイベント量によって増えます。必ず利用量を確認してください。
- この教材のサンプル検出は、EBSのマルウェアスキャンを開始しません。実際のEC2やコンテナでスキャンが走った場合は、スキャン量に応じたGuardDuty料金に加え、EBSスナップショットなどの関連料金が発生することがあります。
- 使い終わっても検出器を残すと、そのリージョンで分析が続き、イベント量に応じた課金が続きます。必ず[削除](#削除)まで実施してください。

無料試用の残り日数とデータソースごとの推定利用料は、GuardDutyコンソールのUsage(使用状況)画面で確認できます。AWS Cost Explorerの数値は反映に時間がかかります。

## 前提

- 研修・検証に使えるAWSアカウントがあること。本番アカウントや、ほかの利用者のGuardDuty設定を壊してはいけないアカウントでは実施しないでください。AWS Organizationsの委任管理者によってGuardDutyが集中管理されているメンバーアカウントも、この教材の対象外です。
- AWS CLI v2と、CloudFormationおよびGuardDutyを操作できる認証情報があること。
- 次の操作ができること。
  - CloudFormationの変更セットとスタック操作: `cloudformation:CreateChangeSet`、`cloudformation:DescribeChangeSet`、`cloudformation:ExecuteChangeSet`、`cloudformation:DeleteChangeSet`、`cloudformation:CreateStack`、`cloudformation:UpdateStack`、`cloudformation:DeleteStack`、`cloudformation:DescribeStacks`、`cloudformation:DescribeStackEvents`、`cloudformation:GetTemplateSummary`
  - GuardDutyの検出器と検出の操作: `guardduty:CreateDetector`、`guardduty:UpdateDetector`、`guardduty:DeleteDetector`、`guardduty:GetDetector`、`guardduty:ListDetectors`、`guardduty:CreateSampleFindings`、`guardduty:ListFindings`、`guardduty:GetFindings`、`guardduty:TagResource`
  - 初めて有効化するときは、GuardDuty用とMalware Protection用のサービスリンクロールを作る`iam:CreateServiceLinkedRole`も必要です。管理者相当の研修用IAM identityなら、通常はこれらを含みます。
- 実施するリージョンでGuardDutyがまだ有効になっていないこと。検出器はアカウント・リージョンごとに1つだけです。

この教材は東京リージョン(ap-northeast-1)で実施します。保護プランの提供状況はリージョンで異なります。ほかのリージョンで行うときは、すべてのコマンドで同じリージョンに読み替え、対象リージョンがテンプレートの保護プランに対応しているかを確認してください。

```bash
export AWS_REGION=ap-northeast-1
export AWS_DEFAULT_REGION="$AWS_REGION"
export STACK_NAME=guardduty-lab
```

AWS CLIの認証情報とリージョンを確認します。

```bash
aws sts get-caller-identity
aws configure get region
```

`aws configure get region`が空でも、`AWS_DEFAULT_REGION`を設定していれば以降のコマンドは動きます。認証情報が間違っていないか、表示されたアカウントを必ず確認してください。

次に、対象リージョンに既存の検出器がないことを確認します。

```bash
aws guardduty list-detectors --query 'DetectorIds' --output text
```

何も表示されないか、`None`だけなら進めます。検出器IDが表示された場合は、このハンズオンのスタックは作らないでください。既存の検出器を消すと、そのリージョンの既存の検出や設定が失われます。既存環境を壊さないよう、GuardDutyが有効になっていない別リージョンか別アカウントを選んでください。

## 手順

### 1. テンプレートを確認する

リポジトリのルートから、このディレクトリに移動してテンプレートを開きます。

```bash
cd aws/guardduty-lab
```

[guardduty-lab.yaml](guardduty-lab.yaml)で、次を確認してください。

- `GuardDutyDetector`の`Enable`が`true`
- `Features`に`S3_DATA_EVENTS`の`ENABLED`がある
- `Features`に`EBS_MALWARE_PROTECTION`の`ENABLED`がある
- 教材で使わない`EKS_AUDIT_LOGS`、`RDS_LOGIN_EVENTS`、`LAMBDA_NETWORK_LOGS`、`RUNTIME_MONITORING`、`AI_PROTECTION`が`DISABLED`になっている

### 2. CloudFormationスタックを作る

```bash
aws cloudformation deploy \
  --stack-name "$STACK_NAME" \
  --template-file guardduty-lab.yaml
```

完了したら、スタックの出力から検出器IDを読みます。

```bash
DETECTOR_ID=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='DetectorId'].OutputValue" \
  --output text)
printf 'DetectorId: %s\n' "$DETECTOR_ID"
```

### 3. GuardDutyと保護プランの状態を確認する

検出器の状態を確認します。

```bash
aws guardduty get-detector \
  --detector-id "$DETECTOR_ID" \
  --query 'Status' \
  --output text
```

`ENABLED`と表示されることを確認します。

次に、保護プランの一覧を確認します。

```bash
aws guardduty get-detector \
  --detector-id "$DETECTOR_ID" \
  --query 'Features[].{Name:Name,Status:Status}' \
  --output table
```

少なくとも次の2行が`ENABLED`になっていることを確認してください。

| Name | Status |
| --- | --- |
| `S3_DATA_EVENTS` | `ENABLED` |
| `EBS_MALWARE_PROTECTION` | `ENABLED` |

あわせて、テンプレートで`DISABLED`にした次の5つを確認してください。

- `EKS_AUDIT_LOGS`
- `RDS_LOGIN_EVENTS`
- `LAMBDA_NETWORK_LOGS`
- `RUNTIME_MONITORING`
- `AI_PROTECTION`

`FLOW_LOGS`、`CLOUD_TRAIL`、`DNS_LOGS`はGuardDutyの基盤の検出データなので、`DISABLED`にできません。`EKS_RUNTIME_MONITORING`や`AI_ANALYST`など、テンプレートにない項目は、リージョンやGuardDuty側の提供状況によって表示が変わることがあります。この教材で必須なのは、上の2つが`ENABLED`で、教材で使わない5つが`DISABLED`になっていることです。料金が心配な場合は、Usage画面とProtection plans画面も確認してください。

### 4. サンプル検出を作る

S3 Protectionに関係する検出と、Malware Protection for EC2の検出結果を模した検出の、2種類のサンプルを作ります。

```bash
aws guardduty create-sample-findings \
  --detector-id "$DETECTOR_ID" \
  --finding-types Discovery:S3/MaliciousIPCaller Execution:EC2/MaliciousFile
```

このコマンドは成功しても何も表示しません。検出が画面に出るまで、数分かかることがあります。

サンプル検出はプレースホルダーの値を使う練習データで、タイトルに`[SAMPLE]`と付きます。実際にS3へ不正アクセスがあったわけでも、EC2でマルウェアが見つかったわけでもありません。`Execution:EC2/MaliciousFile`のサンプルを作っても、EBSスキャンは始まりません。

### 5. コンソールで検出を検索する

1. GuardDutyコンソール`https://console.aws.amazon.com/guardduty/`を開きます。
2. 右上のリージョンが、スタックを作ったリージョンと同じであることを確認します。
3. 左のメニューからFindings(検出)を開きます。
4. 検索条件でFinding typeに`Discovery:S3/MaliciousIPCaller`を指定し、`[SAMPLE]`の付いた行を探します。
5. 行を開き、次を確認します。
   - Severity(重要度)
   - Resource type(対象リソースの種類)
   - どのAPI操作やアクセスが疑わしいとみなされたか
   - Event first seen / Event last seen(最初と最後に観測された時刻)
   - Count(同じ検出として集約された回数)
6. 同じように、Finding typeに`Execution:EC2/MaliciousFile`を指定して検索します。
7. Malware scan detailsやThreats detectedなど、この種の検出で使われる項目の表示場所を確認します。サンプルでは、一部の項目が空またはプレースホルダーになることがあります。

実際の検出では、表示されたリソースが意図したものか、アクセス元やAPI操作に心当たりがあるかを最初に確認します。今回はサンプルなので、対応や除外設定は行わず、表示の読み方だけを確かめます。

### 6. AWS CLIで検出を検索する

コンソールと同じ条件を、AWS CLIでも検索します。

```bash
CRITERIA='{"Criterion":{"type":{"Eq":["Discovery:S3/MaliciousIPCaller","Execution:EC2/MaliciousFile"]},"service.archived":{"Eq":["false"]}}}'
FINDING_IDS=$(aws guardduty list-findings \
  --detector-id "$DETECTOR_ID" \
  --finding-criteria "$CRITERIA" \
  --query 'FindingIds' \
  --output text)
printf 'FindingIds: %s\n' "$FINDING_IDS"
```

IDが表示されたら、内容を表形式で確認します。

```bash
read -r -a FINDING_ID_LIST <<< "$FINDING_IDS"
if ((${#FINDING_ID_LIST[@]})) && [ "${FINDING_ID_LIST[0]}" != "None" ]; then
  aws guardduty get-findings \
    --detector-id "$DETECTOR_ID" \
    --finding-ids "${FINDING_ID_LIST[@]}" \
    --query 'Findings[].{Type:Type,Severity:Severity,ResourceType:Resource.ResourceType,Title:Title}' \
    --output table
else
  echo '検出がまだありません。数分待ってから list-findings を再実行してください。'
fi
```

`Type`に2種類のサンプル検出が出れば、このハンズオンの確認は完了です。IDが出ないときは、数分待ってから`list-findings`のコマンドだけ再実行してください。

Finding typeの意味は[GuardDuty finding types](https://docs.aws.amazon.com/guardduty/latest/ug/guardduty_finding-types-active.html)で確認できます。サンプル検出の仕組みは[Generating sample findings in GuardDuty](https://docs.aws.amazon.com/guardduty/latest/ug/sample_findings.html)に説明があります。

## うまくいかないとき

代表的なトラブルシュートを症状ごとにまとめます。

### `aws cloudformation deploy`が検出器の作成に失敗する

CloudFormationのイベントに、検出器がすでにある旨や`CreateDetector`の権限不足が出ていないか確認します。

```bash
aws cloudformation describe-stack-events \
  --stack-name "$STACK_NAME" \
  --query 'StackEvents[?ResourceStatus==`CREATE_FAILED`].[LogicalResourceId,ResourceStatusReason]' \
  --output table
```

検出器がすでにある場合は、リージョンを変えるのが安全です。既存の検出器を削除すると、既存の検出と設定が失われます。権限不足の場合は、[前提](#前提)の権限と、AWS OrganizationsのSCPでGuardDutyが制限されていないかを確認してください。

機能名が無効である、またはリージョンで対応していないというエラーの場合は、東京リージョンで実施してください。対象外の保護プランの行をテンプレートから消すと、その保護プランが既定で有効になることがあるため、消さずに対応しているリージョンを選んでください。

最初の作成に失敗したスタックは`ROLLBACK_COMPLETE`で残り、そのままでは再デプロイできません。まず状態を確認します。

```bash
aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query 'Stacks[0].StackStatus' \
  --output text
```

`ROLLBACK_COMPLETE`なら、失敗の原因を直し、失敗したスタックを削除してから[手順2](#2-cloudformationスタックを作る)をやり直してください。

```bash
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"
```

### `get-detector`で`Features`が空、または期待した機能が`ENABLED`にならない

- AWS CLIが古い場合は、v2の新しい版に更新して再実行してください。
- リージョンを間違えていないか、`aws configure get region`と`AWS_REGION`を確認してください。
- AWS Organizationsの委任管理者アカウントで設定が管理されている場合は、メンバーアカウントから変更できないことがあります。組織の管理者に確認してください。
- リージョンによって使える機能が違います。GuardDutyコンソールのProtection plans画面でも状態を確認してください。

### サンプル検出が見つからない

- 正しいリージョンと`DETECTOR_ID`を使っているか確認してください。
- 数分待ってから再検索してください。
- コンソールではCurrent findings(現在の検出)を開いているか確認してください。Archived findingsだけを表示していないかもあわせて確認してください。
- CLIの検索では、`service.archived`を`false`にしています。自分でアーカイブした場合は、この条件を外して再検索してください。

### `get-findings`でパラメータが不足しているというエラーになる

`FINDING_IDS`が空のまま`get-findings`を実行しています。手順6の`if`文ごと実行するか、`list-findings`でIDが表示されてから再実行してください。

### 料金が想定より高い

- GuardDutyコンソールのUsage画面で、どのデータソースの量が多いか確認してください。
- ほかのリージョンでもGuardDutyが有効になっていないか確認してください。GuardDutyはリージョンごとに有効化・無効化します。
- ほかのワークロードが発行したCloudTrailイベントやS3データイベントも分析対象です。研修用アカウント以外で実施した場合は、すぐに[削除](#削除)へ進み、Cost Explorerでサービスとリージョンを絞って確認してください。

## 削除

検出器を残すと分析と課金が続くため、使い終わったら必ず削除します。スタックを削除すると、テンプレートが作った検出器も削除され、そのリージョンのGuardDutyは無効化されます。検出器の削除では、既存の検出とGuardDutyの設定も失われます。公式の説明は[Suspending or disabling GuardDuty](https://docs.aws.amazon.com/guardduty/latest/ug/guardduty_suspend-disable.html)を参照してください。

最初に、対象のリージョンとスタック名を設定し直します。別のターミナルを開いたときは、作成時の環境変数は引き継がれません。東京以外のリージョンで実施した場合は、`AWS_REGION`の値を**実際にスタックを作ったリージョン**に書き換えてから実行してください。スタック名を変えた場合は`STACK_NAME`も同じです。

```bash
export AWS_REGION=ap-northeast-1
export AWS_DEFAULT_REGION="$AWS_REGION"
export STACK_NAME=guardduty-lab
```

アカウントと、削除するスタックが見つかることを確認します。

```bash
aws sts get-caller-identity
aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query 'Stacks[0].{Name:StackName,Status:StackStatus,DetectorId:Outputs[?OutputKey==`DetectorId`]|[0].OutputValue}' \
  --output table
```

表示された`DetectorId`は、手順3で検出器を見分けるときに使うので控えておきます。まだ削除していないのに`does not exist`と表示された場合は、リージョン、スタック名、アカウントのどれかが作成時と違います。存在しないスタックに`delete-stack`を実行してもエラーにならず、検出器と課金が残ったことに気づけないため、直してから先へ進んでください。

### 1. スタックを削除する

```bash
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"
```

`wait`がエラーで終わった場合は、スタックが`DELETE_FAILED`になっている可能性があります。手順2と3へ進んでください。

### 2. 検出器が残っていないことを確認する

```bash
echo "確認するリージョン: $AWS_REGION"
aws guardduty list-detectors --query 'DetectorIds' --output text
```

スタックを作ったリージョンで、何も表示されないか`None`だけなら、そのリージョンのGuardDutyは無効化されています。手順1の`wait`もエラーなく終わっていれば、[手順4](#4-残存物と料金を確認する)へ進みます。検出器がなくても`wait`がエラーだった場合は、手順3の後半にあるスタックの再削除を行います。

### 3. 検出器やスタックが残った場合だけ、削除する

スタックの削除に失敗した場合や、検出器が残っている場合だけ、次を実行します。`delete-detector`は検出と設定を消します。このハンズオンで作った検出器であることを確認してから実行してください。ハンズオン以前からあった検出器かもしれない場合は、実行しないで管理者に確認してください。

```bash
read -r -p '残った検出器ID: ' LEFT_DETECTOR_ID
aws guardduty update-detector --detector-id "$LEFT_DETECTOR_ID" --no-enable
aws guardduty delete-detector --detector-id "$LEFT_DETECTOR_ID"
```

`update-detector --no-enable`は分析を止める suspend です。`delete-detector`は検出器を消し、そのリージョンのGuardDutyを無効化します。再度確認します。

```bash
aws guardduty list-detectors --query 'DetectorIds' --output text
```

検出器を手動で削除しても、`DELETE_FAILED`のスタックは残ります。検出器がなくなったことを確認してから、スタックをもう一度削除します。

```bash
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"
```

再び失敗した場合は、次のコマンドで理由を確認します。権限不足などの原因を直してから、もう一度削除してください。

```bash
aws cloudformation describe-stack-events \
  --stack-name "$STACK_NAME" \
  --query 'StackEvents[?ResourceStatus==`DELETE_FAILED`].[LogicalResourceId,ResourceStatusReason]' \
  --output table
```

### 4. 残存物と料金を確認する

この教材のテンプレートはS3バケット、EC2、EBSスナップショットを作りません。サンプル検出もEBSスキャンを開始しないため、この教材だけを実施した場合はスキャン用のEBSリソースは残りません。既存ワークロードがあるアカウントで実際のスキャンが走った場合は、EBSスナップショットの残存も確認してください。GuardDutyのサービスリンクロールは残ることがありますが、それ自体には料金はかかりません。必要に応じて、GuardDutyコンソールのUsage画面とAWS Cost Explorerで、対象リージョンのGuardDutyの料金が増えていないことを確認してください。
