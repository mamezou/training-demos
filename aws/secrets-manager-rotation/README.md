# Secrets Manager の自動ローテーション・ハンズオン

RDS for MySQL のパスワードを AWS Secrets Manager に保存し、Lambda 関数で 30 日ごとに自動で変更します。シークレットはカスタマーマネージド KMS キーで暗号化します。30 日待たなくても、手動でローテーションを起動して一連の動きを確認できます。

教材・検証用の構成です。自習用の AWS アカウントで実施してください。所要時間の目安は 60〜90 分で、RDS の作成と削除の待ち時間を含みます。

## 構成と学習目標

```mermaid
flowchart LR
  sm["Secrets Manager<br>DbSecret(30 日ごと)"]
  kms["KMS<br>SecretKey"]
  subgraph vpc["VPC(インターネット接続なし)"]
    rot["Lambda<br>RotationFunction"]
    app["Lambda<br>AppFunction(アプリ役)"]
    ep["インターフェイス<br>エンドポイント"]
    db["RDS for MySQL<br>Database"]
  end
  sm -. "暗号化・復号" .-> kms
  sm -- "① 呼び出し" --> rot
  rot -- "② 読み書き" --> ep
  app -- "AWSCURRENT を取得" --> ep
  ep -- "HTTPS" --> sm
  rot -- "③ パスワード変更（TLS）" --> db
  app -- "ログイン（TLS）" --> db
```

矢印は、リクエストを送る向きです。Lambda 関数から Secrets Manager への HTTPS は、エンドポイントを経由します(関数 → エンドポイント → Secrets Manager)。

配置を含む構成図は [architecture.drawio](architecture.drawio) にあります。[draw.io](https://app.diagrams.net/) で開いてください。リソースはすべて [template.yaml](template.yaml) で作ります(Lambda レイヤーだけは手順 2 で作ります)。

課金を抑えるため、エンドポイントは 1 つの AZ(`SubnetA`)だけに置き、2 つの Lambda 関数も同じサブネットに置きます。`SubnetB` は、2 つ以上の AZ が要る DB サブネットグループのためのものです。本番では、エンドポイントと関数を複数の AZ に置いてください。

この教材で確認できること:

- ローテーション関数が `createSecret` → `setSecret` → `testSecret` → `finishSecret` の順に呼ばれ、ステージングラベルが移っていく流れ
- パスワードが変わっても、アプリはシークレットを読み直すだけでログインできること
- カスタマーマネージドキーで暗号化したシークレットに必要な IAM 権限(`kms:Decrypt` と `kms:GenerateDataKey`)

| ステップ | 関数がすること | ラベルの状態 |
| --- | --- | --- |
| `createSecret` | 新しいパスワードを作り、シークレットの新バージョンとして保存する | 新バージョンに `AWSPENDING` |
| `setSecret` | 現在のパスワード(拒否されたら 1 つ前のパスワード)で DB にログインし、新しいパスワードへ変更する | 変化なし |
| `testSecret` | 新しいパスワードで DB にログインできるか確かめる | 変化なし |
| `finishSecret` | 新バージョンを現在の値にする | 新バージョンに `AWSCURRENT`、旧バージョンに `AWSPREVIOUS` |

1 人の DB ユーザーのパスワードを変える「シングルユーザー」方式です。`setSecret` から `finishSecret` までの短い間は、`AWSCURRENT` の値ではログインできません。実際のアプリでは、認証エラーのときにシークレットを取得し直して再試行します。

この教材でパスワードを変えるユーザーは、RDS の**マスターユーザー** `labadmin` です。`DbSecret` の `username` を、`Database` の `MasterUsername` にも使っています。関数はこのユーザーでログインし、`ALTER USER USER()` で自分自身のパスワードを変えます。自分のパスワードの変更に特別な権限は要らないので、マスター以外の専用ユーザーにも同じ方式を使えます。ユーザー名を変えたい場合は、スタックを作る前に `SecretStringTemplate` を書き換えてください。作成後にシークレットの `username` だけを変えると、DB にいないユーザーでログインすることになり、失敗します。

> 本番の RDS で、マスターユーザーのパスワードだけを管理したい場合は、Lambda 関数が要らない RDS の「マスターユーザーパスワードの管理」(`ManageMasterUserPassword`)も検討してください。この教材では、仕組みを学ぶために関数を自分で用意します。アプリには、マスターユーザーではなく権限を絞った専用ユーザーを使ってください。

## 課金目安

東京リージョンの概算です(無料枠、税、為替は含みません)。**合計は 1 時間あたり約 0.045 USD、消し忘れると 1 か月で約 33 USD** です。料金は変わることがあるので、始める前に、リンク先で最新の単価を確認してください。

| 対象 | 単価の目安 | 1 時間あたり(USD) | 1 か月あたり(USD) |
| --- | --- | --- | --- |
| [RDS](https://aws.amazon.com/rds/mysql/pricing/) db.t4g.micro(単一 AZ) | 0.025 USD/時 | 0.0250 | 18.25 |
| RDS ストレージ gp3 20 GB | 0.138 USD/GB・月 | 0.0038 | 2.76 |
| [インターフェイスエンドポイント](https://aws.amazon.com/privatelink/pricing/)(1 AZ) | 0.014 USD/時 + データ処理量 | 0.0140 | 10.22 |
| [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/) シークレット 1 個 | 0.40 USD/月 + API 呼び出し | 0.0005 | 0.40 |
| [KMS](https://aws.amazon.com/kms/pricing/) キー 1 個 | 1 USD/月 + リクエスト | 0.0014 | 1.00 |
| Lambda、CloudWatch Logs、API 呼び出しなど | 数回の実行と少量のログ | ごくわずか | ごくわずか |
| **合計** | | **0.0447** | **32.63** |

1 か月は 730 時間(365 日 × 24 時間 ÷ 12)として、時間単価と月額を換算しています。

RDS とエンドポイントは、何も操作しなくても課金されます。**その日のうちに[削除手順](#削除手順)まで終えてください。** RDS を「停止」しても、ストレージなどの課金は続き、7 日後には自動で起動します。

## 前提

- 検証用の AWS アカウント。CloudFormation、IAM、VPC、RDS、Lambda、Secrets Manager、KMS、CloudWatch Logs を操作できる管理者相当の権限があること
- Bash、AWS CLI v2、Python 3.11 以上(pip を含む)、`curl`、`jq`。AWS CloudShell でも実行できます

コマンドは、すべて同じターミナルで、この教材のディレクトリ(`aws/secrets-manager-rotation`)から実行します。実アカウント ID やパスワードを、教材や公開リポジトリに保存しないでください。

## 手順

### 1. 変数を設定し、アカウントを確かめる

名前付きプロファイルを使う場合は、先に `export AWS_PROFILE=<プロファイル名>` を実行します。ターミナルを開き直したときは、このブロックをもう一度実行してください。

```bash
export AWS_REGION=ap-northeast-1
export AWS_DEFAULT_REGION="$AWS_REGION"
export AWS_PAGER=''
export STACK=secrets-manager-rotation-lab
export LAYER_NAME=secrets-manager-rotation-lab-pymysql

# スタックの論理 ID から、実際のリソースの ID を調べる
resource() {
  aws cloudformation describe-stack-resource --stack-name "$STACK" \
    --logical-resource-id "$1" --query StackResourceDetail.PhysicalResourceId --output text
}

aws sts get-caller-identity
```

表示されたアカウントが、検証用のものであることを確認します。

### 2. Lambda レイヤーを作る

Lambda の Python ランタイムには、MySQL に接続するライブラリが入っていません。[PyMySQL](https://pypi.org/project/PyMySQL/) と、RDS のサーバー証明書を検証するための CA 証明書をまとめて、レイヤーとして登録します。

```bash
rm -rf build layer.zip
mkdir build
python3 -m pip install --no-deps --only-binary=:all: --target build/python PyMySQL==1.2.4
curl -fsSL -o build/global-bundle.pem \
  https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
(cd build && python3 -m zipfile -c ../layer.zip python global-bundle.pem)

LAYER_ARN=$(aws lambda publish-layer-version --layer-name "$LAYER_NAME" \
  --zip-file fileb://layer.zip --compatible-runtimes python3.14 \
  --query LayerVersionArn --output text)
echo "$LAYER_ARN"
```

末尾が `:1` のようなバージョン番号で終わる ARN が表示されれば成功です。

### 3. スタックを作る

RDS の作成を含むので、10〜20 分ほどかかります。**ここから課金が始まります。**

```bash
aws cloudformation validate-template --template-body file://template.yaml
aws cloudformation deploy --template-file template.yaml --stack-name "$STACK" \
  --parameter-overrides LayerArn="$LAYER_ARN" --capabilities CAPABILITY_IAM
```

`Successfully created/updated stack` と表示されたら、使う ID を変数に入れます。

```bash
SECRET_ARN=$(resource DbSecret)
KEY_ID=$(resource SecretKey)
ROTATION_LOGS=$(resource RotationLogGroup)
ROTATION_FUNCTION=$(resource RotationFunction)
APP_FUNCTION=$(resource AppFunction)
printf '%s\n' "$SECRET_ARN" "$KEY_ID" "$ROTATION_LOGS" "$ROTATION_FUNCTION" "$APP_FUNCTION"
```

### 4. KMS 暗号化とローテーションの設定を確かめる

```bash
aws secretsmanager describe-secret --secret-id "$SECRET_ARN" \
  --query '{KmsKeyId:KmsKeyId,Enabled:RotationEnabled,Rules:RotationRules,Next:NextRotationDate}'
aws kms describe-key --key-id "$KEY_ID" \
  --query 'KeyMetadata.{Arn:Arn,Manager:KeyManager,State:KeyState}'
aws kms get-key-rotation-status --key-id "$KEY_ID" --query KeyRotationEnabled
```

次の点を確認します。

- `KmsKeyId` が、`describe-key` で表示された `Arn` と同じキーを指し、`Manager` が `CUSTOMER` である
- `Enabled` が `true`、`Rules` の `AutomaticallyAfterDays` が `30` である
- 最後の結果が `true` である

最後の項目は **KMS のキーマテリアル**の自動ローテーションで、DB のパスワードを変える**シークレットのローテーション**とは別の機能です。

### 5. 初回のローテーションが終わったことを確かめる

30 日ごとのローテーションを有効にしているのは、テンプレートの `RotationSchedule` です。これが作られると、最初のローテーションが自動で始まります。

リソースは `DbSecret` → `Database` → `SecretAttachment` → `RotationSchedule` の順に作られます。`SecretAttachment` が `host` や `port` をシークレットに書き込んだ後で始まるので、初回から DB に接続できます。

関数が VPC に接続して呼び出せる状態(`Active`)になったことを確かめてから、終わるまで待ちます。

```bash
aws lambda wait function-active-v2 --function-name "$ROTATION_FUNCTION"
for _ in $(seq 30); do
  ROTATED=$(aws secretsmanager describe-secret --secret-id "$SECRET_ARN" \
    --query LastRotatedDate --output text)
  if [ "$ROTATED" != None ]; then break; fi
  sleep 10
done
echo "LastRotatedDate: $ROTATED"
```

日時が表示されれば完了です。`None` のままなら、[トラブルシュート](#トラブルシュート)を確認してください。

アプリ役の関数で、現在のシークレットを使って DB にログインします。

```bash
aws lambda invoke --function-name "$APP_FUNCTION" response.json
jq . response.json
```

`"login": "ok"` と、使ったシークレットのバージョン `secretVersion` が表示されます。パスワードは表示しません。

### 6. 手動でローテーションする

30 日後の自動実行と同じ処理を、今すぐ起動します。スケジュールの設定は変わりません。

```bash
current_version() {
  aws secretsmanager describe-secret --secret-id "$SECRET_ARN" \
    --query VersionIdsToStages --output json |
    jq -r 'to_entries[] | select(.value | index("AWSCURRENT")) | .key'
}

BEFORE=$(current_version)
aws secretsmanager rotate-secret --secret-id "$SECRET_ARN"
for _ in $(seq 30); do
  AFTER=$(current_version)
  if [ "$AFTER" != "$BEFORE" ]; then break; fi
  sleep 10
done
printf '変更前: %s\n変更後: %s\n' "$BEFORE" "$AFTER"
aws secretsmanager describe-secret --secret-id "$SECRET_ARN" --query VersionIdsToStages
```

変更前と変更後のバージョン ID が異なり、`AWSCURRENT` が新しいバージョンに、`AWSPREVIOUS` が変更前のバージョンに付いていれば成功です。`AWSPENDING` が `AWSCURRENT` と同じバージョンに残っていても問題ありません。

### 7. ログとアプリの動作を確かめる

```bash
aws logs tail "$ROTATION_LOGS" --since 1h --format short
aws lambda invoke --function-name "$APP_FUNCTION" response.json
jq . response.json
```

- ログに `createSecret: succeeded` から `finishSecret: succeeded` までの 4 行が、ローテーションの回数だけあります。
- `secretVersion` が、手順 6 の変更後のバージョン ID と一致します。アプリのコードも設定も変えずに、新しいパスワードでログインできました。

### 8. コードと権限を読む

[template.yaml](template.yaml) の次の箇所を確認します。

- `SecretKey`: キーポリシーで、キーの管理と、暗号化・復号での使用を分けています。使用できるのは Secrets Manager を経由したとき(`kms:ViaService`)だけです。Secrets Manager は呼び出し元の権限で KMS を使うので、サービスプリンシパルへの許可は要りませんが、呼び出し元には IAM の権限も必要です。
- `RotationFunction`: 途中で失敗して再実行されても、同じパスワードを使い回して続きから進めるように書いています。`setSecret` は、まず新しいパスワードでログインを試し、DB が認証を拒否した(1045)ときだけ変更に進みます。変更のためのログインには `AWSCURRENT` を使い、それも拒否されたら、接続先とユーザーが同じ場合に限って `AWSPREVIOUS` を試します。通信や TLS のエラーではパスワードの状態が分からないので、変更せずに失敗させて再実行に任せます。変更の応答だけが失われた場合は、新しいパスワードでログインできれば成功とみなします。DB への接続は TLS で、証明書とホスト名を検証します。Python 3.13 以降で既定になった、より厳しい証明書の形式検査(`VERIFY_X509_STRICT`)だけは外しています。
- `RotationRole`: 対象のシークレットと KMS キーだけを許可しています。KMS の権限は、暗号化コンテキスト `SecretARN` がこのシークレットのときに限ります。
- `AppRole`: シークレットの読み取りと復号だけを許可し、書き込みはできません。
- `RotationPermission`: Secrets Manager からの呼び出しを、同じアカウントのものに限って許可します。

## トラブルシュート

| 症状 | 確認・対処 |
| --- | --- |
| スタックの作成に失敗する | `aws cloudformation describe-stack-events --stack-name "$STACK"` で最初の `CREATE_FAILED` を確認する。状態が `ROLLBACK_COMPLETE` のスタックは更新できないので、[削除手順](#削除手順)で消してから作り直す |
| `LayerArn` の検証エラー | `LAYER_ARN` が空か、末尾のバージョン番号がない。手順 2 をやり直す |
| ログに `No module named 'pymysql'` | レイヤーの zip の直下に `python/pymysql/` があるか、`python3 -m zipfile -l layer.zip` で確認する |
| 初回のローテーションが始まらず、ログも出ない | `aws lambda get-function-configuration --function-name "$ROTATION_FUNCTION" --query '[State,StateReason]'` で状態を確認する。`Active` なら `aws secretsmanager rotate-secret --secret-id "$SECRET_ARN"` で起動し直す。`Failed` なら理由を直し、スタックを作り直す |
| ログに `Task timed out` や `ConnectTimeoutError` | Secrets Manager または DB に届いていない。エンドポイントの状態、プライベート DNS、セキュリティグループ(443 と 3306)を確認する |
| ログに `AccessDeniedException` | メッセージが `secretsmanager:` と `kms:` のどちらの操作かを確認し、`RotationRole` の権限と、`kms:` なら `SecretKey` のキーポリシーも見直す。キーが無効や削除待ちでないことも確認する |
| ログに `CERTIFICATE_VERIFY_FAILED` | CA 証明書のダウンロードに失敗していないか確認し、手順 2 と手順 3 をやり直す |
| ログに `Access denied for user`(1045) | ログインに失敗しており、DB とシークレットのユーザー名かパスワードがずれている。エラーに出たユーザー名を、`aws rds describe-db-instances --db-instance-identifier "$(resource Database)" --query 'DBInstances[0].MasterUsername'` の結果と比べる。違えば、シークレットの `username` を変えていないか確認する。同じなら、RDS のコンソールなどでパスワードを直接変更していないか確認する |
| ログに `KeyError: 'host'` や `KeyError: 'port'` | シークレットに接続先がない。`SecretAttachment` が作成済みか、`put-secret-value` などで値全体を上書きしていないかを確認する |
| `rotate-secret` が「前回のローテーションが完了していない」というエラーになる | 実行中なら数分待つ。続く場合はログで失敗したステップを調べ、原因を直して再実行を待つ。`setSecret` の後に失敗した場合は DB が `AWSPENDING` のパスワードに変わっているので、**このバージョンのラベルを外したり上書きしたりしない** |

## 削除手順

**DB のデータとシークレットは復元できません。** 別のターミナルからでも、ここから順に実行できます。

1. 変数を設定し、アカウントとスタックを確かめます。**作成時にリージョンや名前を変えた場合は、同じ値に書き換えてください。** 名前付きプロファイルを使った場合は、先に `AWS_PROFILE` も設定します。

   ```bash
   export AWS_REGION=ap-northeast-1
   export AWS_DEFAULT_REGION="$AWS_REGION"
   export AWS_PAGER=''
   export STACK=secrets-manager-rotation-lab
   export LAYER_NAME=secrets-manager-rotation-lab-pymysql
   aws sts get-caller-identity
   aws cloudformation list-stack-resources --stack-name "$STACK" \
     --query 'StackResourceSummaries[].[LogicalResourceId,PhysicalResourceId,ResourceStatus]' --output table
   ```

   `does not exist` と表示されたら、リージョンか名前、プロファイルが作成時と違います。先へ進まずに直してください。存在しないスタックを削除してもエラーにならず、消し忘れに気づけません。

2. 削除後の確認に使う ID を控えます。スタックを消した後では調べられません。

   ```bash
   resource() {
     aws cloudformation describe-stack-resource --stack-name "$STACK" \
       --logical-resource-id "$1" --query StackResourceDetail.PhysicalResourceId --output text
   }
   SECRET_ARN=$(resource DbSecret)
   KEY_ID=$(resource SecretKey)
   DB_ID=$(resource Database)
   VPC_ID=$(resource Vpc)
   printf '%s\n' "$SECRET_ARN" "$KEY_ID" "$DB_ID" "$VPC_ID"
   ```

   作成に失敗したスタックでは、一部が空か `None` になります。作られていないリソースなので、手順 5 の対応する確認は不要です。

3. スタックを削除します。RDS、エンドポイント、Lambda 関数、シークレット、ログ、VPC が消え、`SecretKey` の削除が予約されます。DB の最終スナップショットは作りません。

   ```bash
   aws cloudformation delete-stack --stack-name "$STACK"
   aws cloudformation wait stack-delete-complete --stack-name "$STACK"
   ```

   Lambda が VPC に作ったネットワークインターフェイスの片付けを待つため、30 分以上かかることがあります。`DELETE_FAILED` になったら、次のコマンドで原因を確認し、少し待ってから手順 3 をやり直します。

   ```bash
   aws cloudformation describe-stack-events --stack-name "$STACK" \
     --query 'StackEvents[?ResourceStatus==`DELETE_FAILED`].[LogicalResourceId,ResourceStatusReason]' --output table
   ```

4. スタックの外で作った Lambda レイヤーを、全バージョン削除します。手元のファイルも消します。

   ```bash
   for VERSION in $(aws lambda list-layer-versions --layer-name "$LAYER_NAME" \
     --query 'LayerVersions[].Version' --output text); do
     aws lambda delete-layer-version --layer-name "$LAYER_NAME" --version-number "$VERSION"
   done
   rm -rf build layer.zip response.json
   ```

5. 残っていないことを確かめます。

   ```bash
   aws cloudformation describe-stacks --stack-name "$STACK"
   aws rds describe-db-instances --db-instance-identifier "${DB_ID:?手順 2 で控えた値を設定してください}"
   aws rds describe-db-snapshots --db-instance-identifier "${DB_ID:?}" --query 'DBSnapshots[].DBSnapshotIdentifier'
   aws ec2 describe-vpcs --vpc-ids "${VPC_ID:?手順 2 で控えた値を設定してください}"
   aws secretsmanager describe-secret --secret-id "${SECRET_ARN:?手順 2 で控えた値を設定してください}"
   aws lambda list-layer-versions --layer-name "$LAYER_NAME" --query 'LayerVersions[].Version'
   aws logs describe-log-groups --query "logGroups[?contains(logGroupName, '$STACK')].logGroupName"
   aws kms describe-key --key-id "${KEY_ID:?手順 2 で控えた値を設定してください}" \
     --query 'KeyMetadata.{State:KeyState,DeletionDate:DeletionDate}'
   ```

   | 対象 | 期待する結果 |
   | --- | --- |
   | スタック | `does not exist` を含むエラー |
   | DB インスタンス | `DBInstanceNotFound` エラー |
   | DB スナップショット | `[]` |
   | VPC | `InvalidVpcID.NotFound` エラー。VPC がなければ、中のエンドポイントもない |
   | シークレット | `ResourceNotFoundException` エラー |
   | レイヤー、ロググループ | `[]` |
   | KMS キー | `State` が `PendingDeletion`、`DeletionDate` が約 7 日後 |

   `AccessDenied` や認証のエラーは、削除できた証拠になりません。権限を直して確認し直します。

   シークレットに `DeletedDate` が表示された場合は、復旧期間中です。すぐに消すには、次を実行します。

   ```bash
   aws secretsmanager delete-secret --secret-id "${SECRET_ARN:?}" --force-delete-without-recovery
   ```

   2 つのロググループ(`RotationLogGroup` と `AppLogGroup`)は、手順 3 のスタック削除の中で、ログごと消えます。`RetentionInDays: 7` は古いログを消すまでの日数で、ロググループ自体は消しません。そのため、スタックの削除が終わっても残っている場合、待っても自動では消えません。残っていたら、表示された名前を指定して `aws logs delete-log-group --log-group-name <名前>` で削除します。KMS キーは最短でも 7 日間の待機期間があり、すぐには消せません。待機中は、キーの保存料金はかかりません。削除を取り消さないでください。

## ローカル検証(AWS リソースを作成しない)

リポジトリのルートから実行します。`cfn-lint` は別にインストールしてください。

```bash
cfn-lint aws/secrets-manager-rotation/template.yaml
python3 -m unittest discover -s scripts -p 'test_*.py'
python3 scripts/check_cleanup_steps.py
python3 scripts/check_deprecated_runtimes.py
```

単体テストは、テンプレートに埋め込んだローテーション関数を、AWS と DB の代わりになる偽物で動かします。実アカウントでの動作確認の代わりにはなりません。

## 参考

- [Lambda 関数によるローテーション](https://docs.aws.amazon.com/secretsmanager/latest/userguide/rotate-secrets_lambda.html)
- [ローテーション関数の実行ロールに必要な権限](https://docs.aws.amazon.com/secretsmanager/latest/userguide/rotating-secrets-required-permissions-function.html)
- [シークレットの暗号化と復号](https://docs.aws.amazon.com/secretsmanager/latest/userguide/security-encryption.html)
- [ローテーションのトラブルシューティング](https://docs.aws.amazon.com/secretsmanager/latest/userguide/troubleshoot_rotation.html)
- [Lambda のランタイムとサポート期限](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html)
