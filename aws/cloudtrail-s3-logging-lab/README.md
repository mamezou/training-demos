# CloudTrail と S3 への監査ログ記録ハンズオン

管理 API の操作を CloudTrail で記録し、非公開の S3 に SSE-KMS 暗号化・バージョニング付きで保存します。目安は 45〜60 分です。自習用 AWS アカウントで実施してください。

記録するのは、証跡を作ったリージョンの管理イベントだけです。**IAM や CloudFront などのグローバルサービスイベントは記録しません。** グローバルサービスイベントは `us-east-1` で発生したものとして扱われ、東京（`ap-northeast-1`）などの単一リージョン証跡には配信されません。IAM 等のグローバルサービスイベントを記録する場合は、マルチリージョン証跡、または `us-east-1` の証跡が必要です（どちらも `IncludeGlobalServiceEvents` を `true` にします）。

## 構成と学習目標

![CloudTrail と S3 の構成図](architecture.svg)

[編集可能な構成図](architecture.drawio) / [CloudFormation テンプレート](template.yaml)

- 単一リージョンの管理イベント（読み取り・書き込み）を記録します。ほかのリージョンの操作と、IAM などのグローバルサービスイベントは対象外です（`IncludeGlobalServiceEvents: false`）。
- S3 はパブリックアクセスを全面ブロックし、TLS を必須にします。CloudTrail の書き込み先をこのアカウントのログパスに限定し、S3/KMS ポリシーを証跡の `aws:SourceArn` で制限します。
- カスタマーマネージド KMS キーは自動ローテーションを有効にし、S3 と証跡の両方に指定します。S3 Bucket Key は使いません。
- 現行オブジェクトは 30 日、非現行バージョンは非現行化から 7 日で期限切れとし、期限切れ削除マーカーと未完了マルチパートアップロードも片付けます。期限切れ処理は非同期なので、終了時は手動で削除します。
- ログファイル検証を有効にします。これは改変検知のためのダイジェスト作成であり、Object Lock による削除防止ではありません。
- S3 データイベント、Insights、CloudTrail Lake は作成しません。有効にすると別に料金がかかります（[課金目安](#課金目安)）。KMS 管理イベントは記録対象から除外し、暗号化に伴う大量記録を避けます。

## 前提

- AWS CLI v2、Bash、Python 3.11 以上、`jq`、`gzip` を用意します。ローカル検証には PyYAML と `cfn-lint` も必要です。
- 検証専用の認証プロファイルを用意します。CloudFormation、CloudTrail、S3、KMS の作成・閲覧・削除権限が必要です。ログ閲覧には `s3:GetObject` と `kms:Decrypt`、片付けには `s3:ListBucketVersions`、`s3:DeleteObjectVersion`、マルチパートの一覧・中止権限も必要です。SCP や権限境界の制限にも注意してください。
- 既存の組織証跡・管理イベントの証跡を確認します。既存証跡を変更せず、追加コピーの料金が発生する場合は課金欄を確認してください。
- 以下はこのディレクトリで実行します。プロファイルとリージョンを実環境に合わせ、返されたアカウント・ARN が検証対象であることを確認してから作成します。実アカウント ID やログを教材・公開リポジトリに保存しないでください。

```bash
export AWS_PROFILE=training
export AWS_REGION=ap-northeast-1
export AWS_DEFAULT_REGION="$AWS_REGION"
export AWS_PAGER=''
export STACK=cloudtrail-s3-logging-lab
aws sts get-caller-identity --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws cloudtrail describe-trails --include-shadow-trails --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

## 1. テンプレートを検証して作成

同じアカウント・リージョンで証跡名が重複しないよう、スタック名と同じ名前を使います。別の実習では `STACK` を変えてください。

```bash
cfn-lint template.yaml
aws cloudformation validate-template --template-body file://template.yaml \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws cloudformation deploy --template-file template.yaml --stack-name "$STACK" \
  --parameter-overrides TrailName="$STACK" \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

`CREATE_COMPLETE` 後、出力値を保存します。途中でシェルを閉じた場合は、前提の変数と以下の出力を再取得してください。[削除手順](#削除手順)は、別のターミナルからでも単独で実行できます。

```bash
OUTPUTS=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query 'Stacks[0].Outputs' --output json --profile "$AWS_PROFILE" --region "$AWS_REGION")
BUCKET=$(jq -r '.[] | select(.OutputKey=="BucketName") | .OutputValue' <<< "$OUTPUTS")
TRAIL=$(jq -r '.[] | select(.OutputKey=="TrailArn") | .OutputValue' <<< "$OUTPUTS")
KEY_ID=$(jq -r '.[] | select(.OutputKey=="KeyId") | .OutputValue' <<< "$OUTPUTS")
aws cloudtrail get-trail-status --name "$TRAIL" --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3api get-bucket-encryption --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3api get-bucket-versioning --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3api get-public-access-block --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3api get-bucket-lifecycle-configuration --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

期待値は `IsLogging: true`、`SSEAlgorithm: aws:kms`、`Status: Enabled`、パブリックアクセスブロックの 4 項目がすべて `true` です。

## 2. 管理イベントを発生させる

この証跡のタグを追加し、設定を読み取ります。実行時刻を UTC で控えます。

```bash
date -u
aws cloudtrail add-tags --resource-id "$TRAIL" --tags-list Key=LabExercise,Value=management-event \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws cloudtrail get-trail --name "$TRAIL" --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

`AddTags`（書き込み）と `GetTrail`（読み取り）が観察対象です。S3 の `PutObject` などのデータイベントは本教材では記録しません。

## 3. 配信とログ内容を確認

通常は数分程度で配信されますが即時性は保証されません。5〜15 分ほど待ち、次を再実行します。`LatestDeliveryError` があればトラブルシュートを参照してください。

```bash
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text \
  --profile "$AWS_PROFILE" --region "$AWS_REGION")
PREFIX="AWSLogs/$ACCOUNT_ID/CloudTrail/$AWS_REGION/"
aws cloudtrail get-trail-status --name "$TRAIL" --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3 ls "s3://$BUCKET/$PREFIX" --recursive --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

一覧から `.json.gz` のキーを 1 件コピーして `LOG_OBJECT` に設定します。直前の操作がまだ入っていなければ、後から配信されたファイルも確認してください。

```bash
LOG_OBJECT='AWSLogs/<ACCOUNT_ID>/CloudTrail/<REGION>/<YYYY>/<MM>/<DD>/<LOG_FILE>.json.gz'
aws s3api head-object --bucket "$BUCKET" --key "$LOG_OBJECT" \
  --query '{Encryption:ServerSideEncryption,Key:SSEKMSKeyId,Version:VersionId}' \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
aws s3 cp "s3://$BUCKET/$LOG_OBJECT" ./sample-log.json.gz --profile "$AWS_PROFILE" --region "$AWS_REGION"
gzip -dc sample-log.json.gz | jq '.Records[] | select(.eventSource=="cloudtrail.amazonaws.com") | {eventTime,eventName,awsRegion,readOnly,userIdentity}'
```

`aws:kms`、作成した KMS キーの ARN、空でない `VersionId` を確認します。`eventName`、`readOnly`、`userIdentity` を操作した主体・時刻と照合してください。イベント履歴だけでは S3 への配信確認にはなりません。

ダイジェストは `AWSLogs/<ACCOUNT_ID>/CloudTrail-Digest/` に配信されます。最初の配信には約 1 時間かかる場合があります。任意で次を実行します（`START_TIME` は実習開始の UTC ISO 8601 時刻に置換）。ダイジェスト未配信時や検証対象のログがない時点では検証成功を確認できません。

```bash
START_TIME='<YYYY-MM-DDTHH:MM:SSZ>'
aws cloudtrail validate-logs --trail-arn "$TRAIL" --start-time "$START_TIME" \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

## トラブルシュート

| 症状 | 確認・対処 |
| --- | --- |
| 作成失敗・ロールバック | CloudFormation のイベントを確認。証跡名の重複、SCP、KMS/S3 の権限、リージョンを確認し、失敗スタックも後述の削除対象にする |
| ログが来ない | `IsLogging`、`LatestDeliveryError`、`LatestDeliveryTime` を確認。操作したリージョンと `PREFIX` を照合し、配信を待つ。証跡ARN、KMS暗号化コンテキスト、バケットポリシーを照合する |
| ダウンロードが AccessDenied | S3 読み取りと KMS 復号の IAM 権限を両方確認。キーが無効・削除待機中でないか確認する |
| IAM の操作が記録されない | 東京などの単一リージョン証跡には、IAM 等のグローバルサービスイベントは配信されない。記録するには、マルチリージョン証跡または `us-east-1` の証跡が必要（どちらも `IncludeGlobalServiceEvents: true`）。直近 90 日の操作を見るだけなら、`us-east-1` の CloudTrail イベント履歴で確認できる |
| 特定の API がない | KMS 管理イベントは除外。データイベントは対象外。他リージョン操作は実習リージョンで再実行する |
| BucketNotEmpty / DELETE_FAILED | `aws s3 rm --recursive` だけでは旧バージョンと削除マーカーは消えない。停止状態を確認し、削除補助スクリプトを再実行してからスタック削除を再試行する |

## 課金目安

2026-12-25 に公式料金ページを確認。東京リージョンで少量（ログ 10 MB 以下、S3 リクエスト 1,000 回以下）、約 1 時間で終了する想定です。無料枠・クレジット・税・為替を除いた**予算目安は 0.10 USD 程度**ですが、上限保証ではありません。

- [CloudTrail 料金](https://aws.amazon.com/cloudtrail/pricing/): 管理イベントの最初のコピーは無料。既存の組織証跡などと重複する追加コピーは 100,000 イベントあたり 2 USD。アカウント全体の操作量に依存します。
- **有料になる追加設定**: データイベント（S3 のオブジェクト操作、Lambda の呼び出しなど）と CloudTrail Insights は、有効にすると課金されます。管理イベントの「最初のコピーは無料」は適用されません。データイベントは S3 への配信 100,000 件あたり 0.10 USD、Insights は分析 100,000 件あたり、Insights の種類ごとに管理イベントで 0.35 USD、データイベントで 0.03 USD です。操作量に比例して増え、本教材の予算には含みません。試す場合は対象のバケットや関数を絞り、終わったら無効にしてください。
- [KMS 料金](https://aws.amazon.com/kms/pricing/): キー 1 本は月 1 USD を時間按分（730 時間なら約 0.0014 USD/時）。リクエストも料金条件を確認。削除待機中はキー保存料金の対象外ですが、削除を取り消す場合は扱いが変わります。
- [S3 料金](https://aws.amazon.com/s3/pricing/): Standard の保存量、PUT/GET/LIST、外部へのダウンロードが課金対象。旧バージョンも保存料金がかかります。上記予算は少量リクエスト・少量保存の余裕を含む概算です。

停止だけでは S3/KMS は削除されません。ライフサイクル任せにせず、当日中に次を実施してください。

## 削除手順

**本教材で作ったログをすべて失います。** 監査保存義務のある環境では実施せず、検証用スタック・バケットであることを再確認します。

別のターミナルを開いた場合も、ここから順に実行できます。作成時の環境変数は引き継がれないため、最初に設定し直します。

1. この教材のディレクトリ（`aws/cloudtrail-s3-logging-lab`）へ移動し、変数を設定します。**東京以外のリージョンで作成した場合は、`AWS_REGION` を実際に作成したリージョンに書き換えてください。** プロファイル名やスタック名を変えた場合も同じです。

   ```bash
   export AWS_PROFILE=training
   export AWS_REGION=ap-northeast-1
   export AWS_DEFAULT_REGION="$AWS_REGION"
   export AWS_PAGER=''
   export STACK=cloudtrail-s3-logging-lab
   ```

2. アカウントとスタックの存在を確認し、出力値を再取得します。

   ```bash
   unset OUTPUTS BUCKET TRAIL KEY_ID
   aws sts get-caller-identity --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws cloudformation describe-stacks --stack-name "$STACK" \
     --query 'Stacks[0].{Name:StackName,Status:StackStatus,Created:CreationTime}' --output table \
     --profile "$AWS_PROFILE" --region "$AWS_REGION"
   OUTPUTS=$(aws cloudformation describe-stacks --stack-name "$STACK" \
     --query 'Stacks[0].Outputs' --output json --profile "$AWS_PROFILE" --region "$AWS_REGION")
   BUCKET=$(jq -r '.[]? | select(.OutputKey=="BucketName") | .OutputValue' <<< "$OUTPUTS")
   TRAIL=$(jq -r '.[]? | select(.OutputKey=="TrailArn") | .OutputValue' <<< "$OUTPUTS")
   KEY_ID=$(jq -r '.[]? | select(.OutputKey=="KeyId") | .OutputValue' <<< "$OUTPUTS")
   if [ -n "$BUCKET" ] && [ -n "$TRAIL" ] && [ -n "$KEY_ID" ]; then
     printf 'BUCKET=%s\nTRAIL=%s\nKEY_ID=%s\n' "$BUCKET" "$TRAIL" "$KEY_ID"
   else
     echo '中断: 出力値を取得できません。次の手順へ進まないでください。' >&2
   fi
   ```

   3 つの値が表示されたら控えておきます。スタックを削除すると、出力値は取得できません。「中断」と表示されたら、**ここで止めて**原因を確認します。

   - `does not exist` と表示された: リージョン、プロファイル、スタック名のどれかが作成時と違います。手順 1 に戻って直します。存在しないスタックに `delete-stack` を実行してもエラーにならず、リソースと課金が残ったことに気づけません。
   - スタックはあるが出力値がない: 作成に失敗したスタックです。[作成に失敗したスタックの削除](#作成に失敗したスタックの削除)へ進みます。

3. 証跡の記録を止めます。

   ```bash
   aws cloudtrail stop-logging --name "${TRAIL:?手順 2 で再取得してください}" \
     --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws cloudtrail get-trail-status --name "${TRAIL:?手順 2 で再取得してください}" --query IsLogging \
     --profile "$AWS_PROFILE" --region "$AWS_REGION"
   ```

4. `false`（記録停止）を確認し、配信中の処理が落ち着くまで数分待ちます。`LogBucket` を空にし、全バージョン・削除マーカー・未完了マルチパートアップロードを削除します。[補助スクリプト](empty-bucket.py) はスタックの出力値と確認用バケット名の一致、証跡の停止、バケット所有者を確認します。1,000 件を超えても繰り返し処理し、API の個別削除エラー時は停止します。

   ```bash
   python3 empty-bucket.py --profile "$AWS_PROFILE" --region "$AWS_REGION" \
     --stack-name "$STACK" --confirm-bucket "${BUCKET:?手順 2 で再取得してください}"
   aws s3api list-object-versions --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws s3api list-multipart-uploads --bucket "$BUCKET" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   ```

5. 一覧に `Versions`、`DeleteMarkers`、`Uploads` が残っていないことを確認し、スタックを削除します。これにより証跡・バケットポリシー・空のバケットを削除し、`LogKey` の削除を予約します。保持指定はありません。

   ```bash
   aws cloudformation delete-stack --stack-name "$STACK" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws cloudformation wait stack-delete-complete --stack-name "$STACK" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   ```

   `DELETE_FAILED` の場合はスタックイベントを確認します。遅れてログが届いた場合は補助スクリプトを再実行します。証跡が既に削除されて補助スクリプトが停止する場合は、S3 コンソールでこのバケットの「空にする」を実行して全バージョンを削除し、スタック削除を再試行します。リソースを保持して成功扱いにはしません。

6. スタック・バケット・証跡・KMS キーの状態を確認します。最初の 3 つは、次の表のエラーが返れば削除済みです。

   ```bash
   aws cloudformation describe-stacks --stack-name "$STACK" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws s3api head-bucket --bucket "${BUCKET:?控えた値を設定してください}" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws cloudtrail get-trail --name "${TRAIL:?控えた値を設定してください}" --profile "$AWS_PROFILE" --region "$AWS_REGION"
   aws kms describe-key --key-id "${KEY_ID:?控えた値を設定してください}" \
     --query 'KeyMetadata.{State:KeyState,DeletionDate:DeletionDate}' \
     --profile "$AWS_PROFILE" --region "$AWS_REGION"
   ```

   | 対象 | 期待値 |
   | --- | --- |
   | スタック | `does not exist` を含む `ValidationError` |
   | バケット | `404`（`403` は削除成功の証拠ではない） |
   | 証跡 | `TrailNotFoundException` |
   | KMS キー | `State` が `PendingDeletion` で、`DeletionDate` が約 7 日後 |

   KMS キーは即時には削除されません。削除予定日を過ぎてから、キーがなくなったことを再確認します。キーを再有効化したり、削除を取り消したりしないでください。ローカルの `sample-log.json.gz` も不要なら削除します。

### 作成に失敗したスタックの削除

作成に失敗したスタックには出力値がなく、補助スクリプトは何も削除せずに停止します。残っているリソースと物理 ID を確認します。

```bash
aws cloudformation list-stack-resources --stack-name "$STACK" \
  --query 'StackResourceSummaries[].[LogicalResourceId,PhysicalResourceId,ResourceStatus]' --output table \
  --profile "$AWS_PROFILE" --region "$AWS_REGION"
```

1. `ResourceStatus` が `DELETE_COMPLETE` 以外の `Trail` があれば、物理 ID を `TRAIL` に設定し、削除手順 3 のコマンドで記録を止めます。
2. `LogBucket` が残っていて中身がある場合は、S3 コンソールでこのバケットの「空にする」を実行し、全バージョンを削除します。
3. 削除手順 5 のコマンドでスタックを削除します。
4. 表の物理 ID を `BUCKET`、`TRAIL`、`KEY_ID` に設定し、削除手順 6 で確認します。物理 ID がないリソースは作成されていないため、確認は不要です。

## ローカル検証（AWS リソースを作成しない）

リポジトリのルートから実行します。

```bash
cfn-lint aws/cloudtrail-s3-logging-lab/template.yaml
python3 scripts/check_deprecated_runtimes.py
python3 scripts/check_cleanup_steps.py
python3 -m unittest discover -s scripts -p 'test_*.py'
git diff --check
```

構成図を編集した場合は、draw.io Desktop で `architecture.drawio` を開いて SVG に書き出すか、Linux では次のコマンドで `architecture.svg` を更新します。

```bash
xvfb-run -a drawio --no-sandbox --export --format svg --svg-theme light --border 20 \
  --output aws/cloudtrail-s3-logging-lab/architecture.svg aws/cloudtrail-s3-logging-lab/architecture.drawio
```

グローバルサービスイベントの根拠: [CloudFormation の `IncludeGlobalServiceEvents`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-cloudtrail-trail.html)、[CloudTrail の概念](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-concepts.html)。

ポリシーの根拠: [CloudTrail の S3 バケットポリシー](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/create-s3-bucket-policy-for-cloudtrail.html)、[CloudTrail の KMS キーポリシー](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/create-kms-key-policy-for-cloudtrail.html)。ローカルの静的検証と実アカウントでの配信・削除確認は別です。
