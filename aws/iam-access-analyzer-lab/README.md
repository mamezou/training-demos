# iam-access-analyzer-lab

AWS IAM Access Analyzerを中心に、S3バケットの外部共有、IAMポリシーの権限過剰、未使用のアクセスキーを見つけて直すハンズオンです。問題のある設定をCloudFormationでわざと作り、**検出 → 修正 → 直ったことの確認**を3回繰り返します。

教材・検証用の構成です。わざと弱くした設定を含むため、本番環境のアカウントでは実行しないでください。

所要時間の目安は60分です。検出結果の反映を待つ時間で前後します。

## 構成

```mermaid
flowchart LR
  ext["外部のアクセス元<br>203.0.113.0/24"]
  subgraph aws["AWSアカウント(信頼ゾーン)"]
    s3["S3バケット<br>SharedBucket"]
    role["IAMロール<br>AppRole"]
    user["IAMユーザー<br>LabUser"]
    ea["外部アクセスアナライザー"]
    pv["ポリシー検証<br>ポリシーシミュレーター"]
    lu["最終使用日時<br>認証情報レポート"]
  end
  ext -- "バケットポリシーで許可" --> s3
  ea -- "① 外部共有を検出" --> s3
  pv -- "② 権限過剰を検出" --> role
  lu -- "③ 未使用のキーを確認" --> user
```

配置を含む構成図は[architecture.drawio](architecture.drawio)にあります。[draw.io](https://app.diagrams.net/)で開いてください。

| 要素 | 内容 |
|---|---|
| [template.yaml](template.yaml) | すべてのリソースを作るテンプレート。パラメータを切り替えて、弱い設定と修正後の設定を行き来する |
| 外部アクセスアナライザー(`ExternalAccessAnalyzer`) | 種類は`ACCOUNT`。このAWSアカウントを信頼ゾーンとし、その外に共有されたリソースを検出する |
| S3バケット(`SharedBucket`) | ブロックパブリックアクセスは4項目とも有効。それでもバケットポリシーで外部に共有している |
| IAMロール(`AppRole`) | `s3:*`と`iam:PassRole`をすべてのリソースに許可している。インスタンスプロファイルがないため、実際に使われることはない |
| IAMユーザー(`LabUser`) | 権限を持たないユーザー。アクセスキーは手順7で作る |
| 未使用アクセスアナライザー(`UnusedAccessAnalyzer`) | **有料**。既定では作らない。手順8(任意)だけで使う |

外部共有の相手には、別のAWSアカウントではなく、文書用に予約されたIPアドレスの範囲`203.0.113.0/24`を使います。インターネット上の実際の送信元にはならないので、2つ目のアカウントを用意せずに、安全に外部共有を再現できます。

## 課金の目安

2026年12月時点の目安です。最新の料金は[IAM Access Analyzerの料金](https://aws.amazon.com/iam/access-analyzer/pricing/)と[S3の料金](https://aws.amazon.com/jp/s3/pricing/)で確認してください。

| 対象 | 料金 |
|---|---|
| 外部アクセスアナライザー、ポリシー検証(`validate-policy`) | 無料 |
| IAMのロール、ユーザー、ポリシーシミュレーター、認証情報レポート | 無料 |
| CloudFormation(このテンプレートで使うリソース) | 無料 |
| S3 | 数十バイトのファイル1個と数回のリクエスト。通常は1円未満 |
| 未使用アクセスアナライザー(**手順8だけ**) | 分析するIAMロールとユーザー1つにつき月0.20 USD。**ラボで作ったものだけでなく、アカウント内のロールとユーザーが対象**。**日割りはなく、作成時に1か月分、その後は毎月1日に1か月分が課金される** |

手順7までなら、ほぼ無料です。手順8は、ロールとユーザーが合わせて100あるアカウントなら、作成した時点で20 USDかかります。すぐに削除しても20 USDのままで、翌月1日まで残すと合計40 USDになります。実行する前に、手順8の方法で見積もってください。

## 前提

- 検証用のAWSアカウント。IAM、S3、CloudFormation、IAM Access Analyzerを操作できる管理者相当の権限があること
- Bashが使える環境。次のどちらか
  - AWS CloudShell
  - AWS CLI v2とGitが入った手元のPC(検証用アカウントの認証を設定済み)

## 手順

コマンドは、すべて同じターミナルで実行してください。途中でターミナルを開き直したら、手順1の`cd`と`export`、手順3の変数の設定、続ける手順の中の関数(`list_findings() {`のような部分)の定義を実行し直します。手順2はやり直しません。

### 1. クローンしてログインを確かめる

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/aws/iam-access-analyzer-lab
export AWS_REGION=ap-northeast-1
export STACK=lab-access-analyzer

aws sts get-caller-identity
```

表示されたアカウントが、検証用のものであることを確かめます。Access Analyzerの外部アクセスの分析は、リージョンごとに行われます。バケットとアナライザーは同じリージョンに置きます。

### 2. Access Analyzerを有効にし、弱い設定を作る

`ACCOUNT`タイプのアナライザーは、1つのアカウントとリージョンに1つしか作れません。すでにあるかを調べます。

```bash
EXISTING_ANALYZER="$(aws accessanalyzer list-analyzers --type ACCOUNT --query 'analyzers[].arn' --output text)"
if [ -n "$EXISTING_ANALYZER" ]; then CREATE_ANALYZER=false; else CREATE_ANALYZER=true; fi
echo "既存: ${EXISTING_ANALYZER:-なし} / 新しく作る: $CREATE_ANALYZER"
```

コマンドがエラーになった場合は判定できていないので、認証と権限を見直してからやり直してください。

スタックを作ります。既存のアナライザーがなければ、ここでAccess Analyzerが有効になります。

```bash
aws cloudformation validate-template --template-body file://template.yaml > /dev/null && echo OK
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides CreateExternalAnalyzer="$CREATE_ANALYZER"
```

`Successfully created/updated stack`と表示されたら完了です。この手順の`deploy`は最初の1回だけ実行します。

### 3. 作られたものを確かめる

以降の手順で使う値を変数に入れます。

```bash
output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --output text \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue"
}
BUCKET="$(output BucketName)"
BUCKET_ARN="$(output BucketArn)"
ROLE="$(output RoleName)"
ROLE_ARN="$(output RoleArn)"
LAB_USER="$(output UserName)"
ANALYZER_ARN="$(aws accessanalyzer list-analyzers --type ACCOUNT --query 'analyzers[].arn' --output text)"
printf '%s\n' "$BUCKET" "$ROLE" "$LAB_USER" "$ANALYZER_ARN"
```

4行とも値が表示されることを確かめます。アナライザーの状態が`ACTIVE`であることも確かめます。

```bash
aws accessanalyzer list-analyzers --type ACCOUNT \
  --query "analyzers[].{name:name,type:type,status:status}" --output table
```

バケットに、ダミーのファイルを1つ置きます。

```bash
echo "access analyzer lab" | aws s3 cp - "s3://$BUCKET/sample.txt"
```

### 4. S3バケットの外部共有を検出する

まず、ブロックパブリックアクセスの設定を見ます。

```bash
aws s3api get-public-access-block --bucket "$BUCKET"
```

4項目とも`true`です。一見すると外部には開いていませんが、Access Analyzerの検出結果を確かめます。通常は自動で分析されますが、すぐに見るためにスキャンを要求します。

```bash
aws accessanalyzer start-resource-scan --analyzer-arn "$ANALYZER_ARN" --resource-arn "$BUCKET_ARN"

list_findings() {
  aws accessanalyzer list-findings-v2 --analyzer-arn "$ANALYZER_ARN" \
    --filter "{\"resource\":{\"eq\":[\"$BUCKET_ARN\"]}}" \
    --query "findings[].{id:id,status:status,type:findingType}" --output table
}
list_findings
```

`status`が`ACTIVE`、`type`が`ExternalAccess`の検出結果が1件表示されます。何も表示されなければ、1〜2分おきに`list_findings`を実行してください。反映に最大30分ほどかかることがあります。

誰に何を許可しているかを、詳細で確かめます。

```bash
FINDING_ID="$(aws accessanalyzer list-findings-v2 --analyzer-arn "$ANALYZER_ARN" \
  --filter "{\"resource\":{\"eq\":[\"$BUCKET_ARN\"]},\"status\":{\"eq\":[\"ACTIVE\"]}}" \
  --query "findings[].id" --output text)"
aws accessanalyzer get-finding-v2 --analyzer-arn "$ANALYZER_ARN" --id "$FINDING_ID" \
  --query "findingDetails[].externalAccessDetails"
```

次の3点を読み取ります。

| 項目 | 期待する値 | 意味 |
|---|---|---|
| `principal` | `"AWS": "*"` | 相手のAWSアカウントやユーザーを限定していない |
| `action` | `s3:GetObject` | オブジェクトを読める |
| `condition` | `aws:SourceIp`が`203.0.113.0/24` | 送信元のIPアドレスだけで制限している |

ブロックパブリックアクセスが止めるのは、S3が「公開」と判定するポリシーだけです。送信元が狭い範囲に固定されたポリシーは公開とみなされないため、止まりません([「公開」の意味](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html))。**ブロックパブリックアクセスが有効でも、外部共有がないとは言えない**ことがわかります。

### 5. 外部共有を解消し、検証する

この共有は不要なものとして、バケットポリシーを取り除きます。CloudFormationで作ったものなので、手で消さずにパラメータで切り替えます。指定しなかったパラメータには、前回の値が使われます。

```bash
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides ExternalShare=disabled
```

バケットポリシーがなくなったことを確かめます。`NoSuchBucketPolicy`のエラーが返れば正しい結果です。

```bash
aws s3api get-bucket-policy --bucket "$BUCKET"
```

もう一度スキャンし、検出結果の変化を見ます。

```bash
aws accessanalyzer start-resource-scan --analyzer-arn "$ANALYZER_ARN" --resource-arn "$BUCKET_ARN"
list_findings
```

`status`が`RESOLVED`になれば、外部共有は解消しています。`ACTIVE`のままなら、1〜2分おきに`list_findings`を実行してください。

意図した共有だった場合は、修正せずに検出結果をアーカイブします。アーカイブは「確認済み」の印を付けるだけで、**アクセスは止まりません**。

| 判断 | 対応 | 検出結果の状態 |
|---|---|---|
| 不要な共有 | ポリシーを直す | `RESOLVED`(自動で変わる) |
| 意図した共有 | 理由を記録してアーカイブする | `ARCHIVED` |

### 6. IAMポリシーの権限過剰を検出し、解消する

ロールに付いているポリシーを取り出し、Access Analyzerのポリシー検証にかけます。

```bash
check_policy() {
  POLICY="$(aws iam get-role-policy --role-name "$ROLE" --policy-name lab-app-access \
    --query PolicyDocument --output json)"
  echo "$POLICY"
  aws accessanalyzer validate-policy --policy-type IDENTITY_POLICY --policy-document "$POLICY" \
    --query "findings[].{type:findingType,code:issueCode}" --output table
}
check_policy
```

`SECURITY_WARNING`の`PASS_ROLE_WITH_STAR_IN_RESOURCE`が表示されます。任意のロールをAWSのサービスに渡せるため、自分より強い権限を持つロールを使われるおそれがある、という警告です。

ポリシー検証は、文法と、よく知られた危険な書き方を調べる機能です。`s3:*`が業務に対して広すぎるかどうかまでは判断できません。そこで、実際に何ができてしまうかをIAMポリシーシミュレーターで確かめます。シミュレーターは判定だけを行い、ファイルの削除などは実行しません。

```bash
simulate() {
  aws iam simulate-principal-policy --policy-source-arn "$ROLE_ARN" \
    --action-names "$1" --resource-arns "$2" --output text \
    --query "EvaluationResults[].[EvalActionName,EvalDecision,EvalResourceName]"
}
check_access() {
  simulate s3:GetObject "$BUCKET_ARN/sample.txt"
  simulate s3:DeleteObject "$BUCKET_ARN/sample.txt"
  simulate s3:GetObject "arn:aws:s3:::example-other-bucket/secret.txt"
  simulate iam:PassRole "$ROLE_ARN"
}
check_access
```

4つとも`allowed`です。このロールの仕事が「ラボのバケットを読むこと」だけだとすると、必要なのは1行目だけで、残りの3つは過剰です。必要な権限だけに絞ります。

```bash
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides PolicyMode=least
```

同じ2つの確認をもう一度実行します。

```bash
check_policy
check_access
```

ポリシー検証の`SECURITY_WARNING`が消え、判定は次のように変わります。変わらなければ、IAMの反映を待って数十秒後に再実行してください。

| 操作 | 修正前 | 修正後 |
|---|---|---|
| ラボのバケットの読み取り | `allowed` | `allowed` |
| ラボのバケットの削除 | `allowed` | `implicitDeny` |
| ほかのバケットの読み取り | `allowed` | `implicitDeny` |
| 任意のロールの受け渡し | `allowed` | `implicitDeny` |

必要な操作が`allowed`のまま残っていることも、権限を絞るときの大事な確認です。

### 7. 未使用のアクセスキーを確認し、無効にする

検出の対象として、使われないアクセスキーを1つ作ります。シークレットアクセスキーは表示も保存もしないので、このキーは誰にも使えません。

```bash
KEY_ID="$(aws iam create-access-key --user-name "$LAB_USER" --query AccessKey.AccessKeyId --output text)"
aws iam list-access-keys --user-name "$LAB_USER" \
  --query "AccessKeyMetadata[].{status:Status,created:CreateDate}" --output table
```

最後に使われた日時を調べます。

```bash
aws iam get-access-key-last-used --access-key-id "$KEY_ID" --query AccessKeyLastUsed
```

`ServiceName`と`Region`が`N/A`で、`LastUsedDate`がなければ、一度も使われていません。

1つずつではなくアカウント全体を調べるときは、認証情報レポートを使います。次のコマンドは、有効なアクセスキーを持つユーザーだけを、キーの作成(更新)日時と最終使用日時とともに表示します。

```bash
aws iam generate-credential-report
aws iam get-credential-report --query Content --output text | base64 --decode |
  awk -F, 'NR == 1 || $9 == "true" { print $1, $10, $11 }
           $14 == "true" { print $1, $15, $16 }'
```

`ReportNotPresent`や`ReportInProgress`のエラーになったら、数秒待って2つ目のコマンドを再実行します。レポートは4時間に1回しか作り直されません。ラボのユーザーが載っていなければ、直前の4時間以内に作られたレポートが返っています。

未使用のキーは、いきなり削除せず、まず無効にします。無効にしただけなら、使っているシステムが見つかったときに元へ戻せます。

```bash
aws iam update-access-key --user-name "$LAB_USER" --access-key-id "$KEY_ID" --status Inactive
aws iam list-access-keys --user-name "$LAB_USER" \
  --query "AccessKeyMetadata[].Status" --output text
```

`Inactive`と表示されることを確かめます。実際の運用では、しばらく様子を見て影響がなければ削除します。このラボでは、すぐに削除します。

```bash
aws iam delete-access-key --user-name "$LAB_USER" --access-key-id "$KEY_ID"
aws iam list-access-keys --user-name "$LAB_USER" --query "length(AccessKeyMetadata)"
```

`0`と表示されれば、未使用のアクセスキーは残っていません。

### 8. (任意・有料)未使用アクセスアナライザーを使う

手順7の確認を継続的に自動で行うのが、未使用アクセスアナライザーです。使われていないロール、アクセスキー、パスワード、権限を検出します。結果が出るまで1日以上かかるので、翌日も続けられる場合だけ実行してください。

**アカウント内のロールとユーザーの数に応じて課金されます。** 課金のされ方は次のとおりです([料金](https://aws.amazon.com/iam/access-analyzer/pricing/)、[費用の監視と最適化](https://aws.amazon.com/blogs/security/monitoring-and-optimizing-the-cost-of-the-unused-access-analyzer-in-iam-access-analyzer/))。

- **日割り計算はありません。** 作成時に1か月分が課金され、その後は毎月1日に1か月分が課金されます。
- **作成直後に削除しても、1か月分かかります。** 削除してから作り直すと、もう一度課金されます。
- **月をまたいで残すと、2か月分かかります。** 結果が出るまで1日以上かかるので、月末には始めないでください。

#### 費用を見積もる

ロールとユーザーの数を調べ、合計に0.20 USDを掛けて1か月分を見積もります。

```bash
aws iam list-roles --query "length(Roles)" --output json
aws iam list-users --query "length(Users)" --output json
```

#### 全リージョンで既存のアナライザーを確かめる

IAMのロールとユーザーは全リージョン共通なので、未使用アクセスアナライザーは、どこか1つのリージョンにあれば十分です。一方、作成数の上限は「1つのアカウントの**1リージョンにつき**、種類ごとに1つ」です。ほかのリージョンに既存のものがあっても作成は成功し、**同じロールとユーザーに二重に課金されるおそれがあります。** 今のリージョンだけでなく、有効なすべてのリージョンを調べます。

```bash
for REGION in $(aws ec2 describe-regions --query "Regions[].RegionName" --output text); do
  if NAMES="$(aws accessanalyzer list-analyzers --region "$REGION" --type ACCOUNT_UNUSED_ACCESS \
    --query "analyzers[].name" --output text)"; then
    echo "$REGION ${NAMES:-なし}"
  else
    echo "$REGION 確認失敗"
  fi
done
```

すべての行が`なし`のときだけ、次へ進みます。何も表示されないときや、`確認失敗`の行があるときは、判定できていません。認証と権限を見直してやり直してください。

どこかのリージョンに名前が表示されたら、新しく作らず、そのリージョンのコンソールで既存のものの検出結果を見てください。AWSが[期間限定の無料のアナライザー](https://aws.amazon.com/about-aws/whats-new/2026/12/iam-extends-no-cost-analyzer/)を作っている場合もあります。

#### 作成して結果を見る

金額に納得できる場合だけ、作成します。**実行した時点で1か月分が課金されます。**

```bash
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides CreateUnusedAccessAnalyzer=true
```

1日以上たってから、検出結果を見ます。

```bash
aws accessanalyzer list-findings-v2 --analyzer-arn "$(output UnusedAnalyzerArn)" \
  --query "findings[].{type:findingType,resource:resource,status:status}" --output table
```

未使用とみなす日数を最短の1日にしているので、ラボのロールは`UnusedIAMRole`として検出される見込みです。手順7で削除したアクセスキーは表示されません。実際の運用では、90日などの長い日数にします。

見終わったら、次の月の1日になる前に、[削除](#削除)まで行うか、このアナライザーだけを消します。

```bash
aws cloudformation deploy --stack-name "$STACK" --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides CreateUnusedAccessAnalyzer=false
```

## うまくいかないとき

### スタックの作成と更新

| 症状 | 原因と対処 |
|---|---|
| アナライザーの作成が、上限の超過や重複のエラーで失敗する | 同じリージョンに、同じ種類のアナライザーがすでにある。[削除](#削除)の手順でスタックを消し、手順2の判定からやり直す |
| スタックが`ROLLBACK_COMPLETE`になり、`deploy`をやり直せない | 作成に失敗したスタックは更新できない。`aws cloudformation describe-stack-events --stack-name "$STACK"`で原因を確かめ、スタックを削除してから作り直す |
| `InsufficientCapabilities`と表示される | `--capabilities CAPABILITY_IAM`が抜けている |
| `iam:CreateServiceLinkedRole`で`AccessDenied`になる | Access Analyzerを初めて使うアカウントでは、サービスにリンクされたロールが作られる。管理者相当の権限で実行する |
| バケットポリシーの作成が`AccessDenied`になる | 組織のポリシー(SCPなど)で制限されている可能性がある。制限は外さず、別の検証用アカウントを使う |
| `No changes to deploy`と表示される | すでに指定した設定になっている。そのまま次へ進む |

### 検出結果

| 症状 | 原因と対処 |
|---|---|
| 検出結果が表示されない | 反映に最大30分ほどかかる。`echo "$AWS_REGION"`がバケットのリージョンと同じか、`aws s3api get-bucket-policy --bucket "$BUCKET"`でポリシーが付いているかも確かめる |
| 初めから`ARCHIVED`になっている | 既存のアナライザーにアーカイブルールがある。そのまま詳細を見て進めてよい。`FINDING_ID`は`list_findings`の`id`から入れる |
| 修正したのに`ACTIVE`のまま | 手順5のスキャンを再実行して待つ。`get-bucket-policy`が`NoSuchBucketPolicy`になっていれば、修正はできている |
| `start-resource-scan`が`ResourceNotFoundException`になる | 作成直後で、まだバケットが認識されていない。数分待って再実行する |
| `ANALYZER_ARN`が空になる | リージョンが違うか、アナライザーがない。手順1の`export`をやり直し、手順3の`list-analyzers`で確かめる |

### 権限とアクセスキー

| 症状 | 原因と対処 |
|---|---|
| 絞ったのにシミュレーターの結果が変わらない | IAMの変更が反映されるまで少し待つ。`check_policy`の出力が`ListLabBucket`と`ReadLabObjects`になっているかを見る |
| 修正後の読み取りも`implicitDeny`になる | `BUCKET_ARN`が空か、違うバケットを指している。手順3の変数の設定をやり直す |
| `create-access-key`が`LimitExceeded`になる | アクセスキーは1人2つまで。`list-access-keys`で確かめ、ラボのユーザーの不要なキーを消す |

## 削除

使い終わったら、必ず削除してください。特に手順8のアナライザーは、残すと毎月1日に1か月分が課金されます。

### 1. 対象を確かめる

ターミナルを開き直した場合も、ここから実行できます。

```bash
export AWS_REGION=ap-northeast-1
export STACK=lab-access-analyzer
BUCKET="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id SharedBucket \
  --query StackResourceDetail.PhysicalResourceId --output text)"
ROLE="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id AppRole \
  --query StackResourceDetail.PhysicalResourceId --output text)"
LAB_USER="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id LabUser \
  --query StackResourceDetail.PhysicalResourceId --output text)"
printf '%s\n' "$BUCKET" "$ROLE" "$LAB_USER"
```

3行とも`lab-access-analyzer`で始まる名前であることを確かめます。空の行があるときや、違う名前のときは、先へ進まないでください。

### 2. バケットとアクセスキーを空にする

スタックは、中身のあるバケットと、アクセスキーが残っているユーザーを削除できません。先に消します。

```bash
aws s3 rm "s3://${BUCKET:?}" --recursive
for KEY in $(aws iam list-access-keys --user-name "${LAB_USER:?}" --query "AccessKeyMetadata[].AccessKeyId" --output text); do
  aws iam delete-access-key --user-name "$LAB_USER" --access-key-id "$KEY"
done
```

### 3. スタックを削除する

```bash
aws cloudformation delete-stack --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --stack-name "$STACK" && echo "削除完了"
```

次のものがまとめて消えます。

- S3バケットとバケットポリシー
- IAMロールと、その中のポリシー`lab-app-access`
- IAMユーザー
- このスタックで作ったアナライザーと、その検出結果

`DELETE_FAILED`になったら、次のコマンドで残ったリソースと理由を確かめます。原因を取り除いてから、もう一度`delete-stack`を実行します。

```bash
aws cloudformation describe-stack-events --stack-name "$STACK" --output table \
  --query "StackEvents[?ResourceStatus=='DELETE_FAILED'].[LogicalResourceId,ResourceStatusReason]"
```

| 残ったリソース | 対処 |
|---|---|
| `SharedBucket` | 中にファイルが残っている。「バケットとアクセスキーを空にする」の`aws s3 rm`をもう一度実行する |
| `LabUser` | アクセスキーか、手で付けたポリシーが残っている。取り除く |
| `AppRole` | 手で付けたポリシーやインスタンスプロファイルが残っている。取り除く |

### 4. 残っていないことを確かめる

```bash
aws s3api head-bucket --bucket "$BUCKET"     # 404 が返る
aws iam get-role --role-name "$ROLE"         # NoSuchEntity が返る
aws iam get-user --user-name "$LAB_USER"     # NoSuchEntity が返る
aws accessanalyzer list-analyzers --query "analyzers[].{name:name,type:type}" --output table
```

最後のコマンドに`lab-access-analyzer-external`と`lab-access-analyzer-unused`が表示されなければ、アナライザーも削除されています。ほかの名前のものは、このラボで作ったものではないので消さないでください。

### 5. スタックの外に残るもの

どれも料金はかかりません。

| 残るもの | 扱い |
|---|---|
| 既存のアナライザーに記録された検出結果 | 手順2で「既存」が表示された場合だけ残る。バケットを消すと`RESOLVED`になり、最後の更新から90日後に自動で消える。手で消す操作は要らない |
| サービスにリンクされたロール`AWSServiceRoleForAccessAnalyzer` | Access Analyzerを初めて使ったときに自動で作られる。残してよい |
| 認証情報レポート | アカウントに1つだけ保持され、次に作ったときに上書きされる |

サービスにリンクされたロールも消したい場合は、**どのリージョンにもアナライザーがない**ことを確かめてから、次のコマンドを実行します。アナライザーを次に作ると、自動で作り直されます。

```bash
aws iam delete-service-linked-role --role-name AWSServiceRoleForAccessAnalyzer
```

## 改善の候補

| 候補 | 理由 |
|---|---|
| EventBridgeで検出結果を通知する | 新しい外部共有に、コンソールを見に行かなくても気づける |
| 組織を信頼ゾーンにしたアナライザーを使う | 組織内のアカウント間の共有を除き、組織の外への共有だけを検出できる |
| カスタムポリシーチェックをCI/CDに組み込む | `check-access-not-granted`などで、禁止した権限を含むポリシーをデプロイ前に止められる。1回0.002 USDの有料API |
| アクセスキーをやめて一時的な認証情報を使う | キーの棚卸しそのものが要らなくなる。GitHub Actionsでの例は[oidc-aws-deploy](../../github/gh300/oidc-aws-deploy/)を参照 |

## 参考

- [IAM Access Analyzerの概要](https://docs.aws.amazon.com/IAM/latest/UserGuide/what-is-access-analyzer.html)
- [IAM Access Analyzerのクォータ](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-quotas.html)
- [ポリシー検証のチェック項目](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-reference-policy-checks.html)
- [未使用のAWS認証情報を見つける](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_credentials_finding-unused.html)
- [IAM Access Analyzerのサービスにリンクされたロール](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-using-service-linked-roles.html)
