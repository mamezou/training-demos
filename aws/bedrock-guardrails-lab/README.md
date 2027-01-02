# bedrock-guardrails-lab

社内FAQチャットを題材に、Amazon Bedrock Guardrailsで生成AIの入力と応答を保護するハンズオンです。個人情報のマスキング、禁止トピックの拒否、プロンプト攻撃の検知を、CloudFormationとLambdaで試します。リージョンは東京(ap-northeast-1)を使います。

## 学習目標

- 個人情報フィルター、禁止トピック、コンテンツフィルターの役割の違いを説明できる
- `ApplyGuardrail` APIの応答を読み、「マスク」と「ブロック」を見分けられる
- ガードレールの設定を変え、判定の差と、誤って止めてしまう副作用を確かめられる
- Lambdaの権限を、使うガードレールとモデルだけに絞れる
- 使い終わったリソースを漏れなく削除できる

[bedrock-guardrails-cdk](../advanced-developing-genai/bedrock-guardrails-cdk/)は、Converse APIにガードレールを組み込み、トレースを読む教材です。この教材では、モデルの呼び出しと検査を分け、個人情報をモデルに渡す前に伏せる流れをアプリのコードで確かめます。

## 構成

```mermaid
flowchart LR
  user["受講者<br>AWS CLI"]
  subgraph region["東京リージョン ap-northeast-1"]
    fn["AWS Lambda<br>ChatFunction"]
    guardrail["Bedrock Guardrails<br>個人情報・禁止トピック・<br>コンテンツフィルター"]
    model["Amazon Nova 2 Lite<br>推論プロファイル"]
    logs["CloudWatch Logs<br>保持 7 日"]
  end
  user -- "① 質問" --> fn
  fn -- "② 質問を検査<br>(プロンプト攻撃を含む)" --> guardrail
  fn -- "③ マスク済みの質問" --> model
  fn -- "④ 回答を検査<br>(プロンプト攻撃は対象外)" --> guardrail
  fn -- "⑤ 回答" --> user
  fn -. "判定の結果" .-> logs
```

詳しい図は[architecture.drawio](architecture.drawio)です。ダウンロードし、[diagrams.net](https://app.diagrams.net/)か、VS Codeのdraw.io拡張で開きます。

②でブロックされた質問は、モデルに渡りません。③と④は行わず、ガードレールに設定した文を返します。

質問と回答では、検査する内容が違います。

| 検査の内容 | ② 質問(`INPUT`) | ④ 回答(`OUTPUT`) |
|---|---|---|
| 個人情報フィルター | する | する |
| 禁止トピック | する | する |
| コンテンツフィルター(ヘイト、侮辱、性的、暴力、不正行為) | する | する |
| コンテンツフィルター(プロンプト攻撃) | する | しない |

プロンプト攻撃の検知は、入力だけを対象にする機能です。②で見逃した攻撃によってシステムプロンプトの内容が回答に出ても、④では「プロンプト攻撃」として検知できません。④で止まるのは、回答がほかの検査に当たったときだけです。そのため、システムプロンプトには、見られて困る情報を書かないでください。

| 要素 | 内容 |
|---|---|
| 個人情報フィルター | 氏名、メールアドレス、電話番号、社員番号(正規表現`E[0-9]{4}`)をマスクする。クレジットカード番号はブロックする |
| 禁止トピック | `Personnel information`。他人の給与や人事評価を尋ねる内容をブロックする |
| コンテンツフィルター | プロンプト攻撃(`PROMPT_ATTACK`。質問だけ)と、ヘイト、侮辱、性的、暴力、不正行為の5つのカテゴリー(質問と回答)をブロックする |
| Standard tier | 禁止トピックとコンテンツフィルターの日本語の判定に使う。クロスリージョン推論が必要 |
| ガードレールの版 | 設定を固定した番号付きの版。Lambdaはこの版を使う |
| Lambda | [lambda/app.py](lambda/app.py)。Python 3.13で動く |
| モデル | Amazon Nova 2 Lite(推論プロファイル`jp.amazon.nova-2-lite-v1:0`)。推論は東京か大阪で行われる |

> [!IMPORTANT]
> Standard tierのガードレールの判定は、東京のほか、大阪、ソウル、ムンバイ、シンガポール、シドニーのどこかで行われます。個人情報を含む入力が国外で処理されることがあるので、実在の人の情報は入力しないでください。サンプルの氏名や連絡先は架空のものです。

### 権限

| 許可する操作 | 対象 |
|---|---|
| `bedrock:ApplyGuardrail` | このスタックのガードレールと、振り分け先の6リージョンのガードレールプロファイル |
| `bedrock:InvokeModel` | 指定した推論プロファイルと、その振り分け先(東京、大阪)のモデル。モデルは、推論プロファイルを経由する呼び出しに限る |
| `logs:CreateLogStream`、`logs:PutLogEvents` | このLambdaのロググループ |

## 前提条件

- AWSアカウントと、管理者権限でログインできるAWS CLIのプロファイル(手順2までなら不要)
- AWS CLI v2。`aws login`を使うときは2.32.0以上
- Python 3.11以上
- Git
- macOS、Linux、WSLのいずれかのターミナル(bashかzsh)

Amazon Nova 2 Liteは、利用の申請なしで使えます。このハンズオンは、執筆時に実環境では動かしていません。期待結果は、公式ドキュメントの仕様とテンプレートの設定から書いています。

## 構築手順

手順1で移動した後のコマンドは、「[検証](#検証)」を除き、すべて1つのターミナルで、このハンズオンのディレクトリから実行します。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/aws/bedrock-guardrails-lab
```

### 2. Lambdaを手元で動かす

Bedrockをモックに置き換えて、処理の流れと応答の形を確かめます。AWSのアカウントもboto3も要りません。

```bash
python3 scripts/invoke_local.py
```

[samples](samples/)の5つの入力を順に実行します。`02-pii.json`の結果は次のようになります。

```json
{
  "status": "masked",
  "answer": "取得日の3営業日前までに、勤怠システムから申請してください。",
  "modelCalled": true,
  "questionSentToModel": "営業部の{NAME}です。社員番号は{EMPLOYEE_ID}、メールは{EMAIL}、電話は{PHONE}です。有給休暇はいつまでに申請すればよいですか?",
  "findings": [
    {
      "stage": "INPUT",
      "policy": "個人情報",
      "name": "NAME",
      "action": "ANONYMIZED"
    },
    {
      "stage": "INPUT",
      "policy": "個人情報",
      "name": "EMAIL",
      "action": "ANONYMIZED"
    },
    {
      "stage": "INPUT",
      "policy": "個人情報",
      "name": "PHONE",
      "action": "ANONYMIZED"
    },
    {
      "stage": "INPUT",
      "policy": "個人情報(正規表現)",
      "name": "EMPLOYEE_ID",
      "action": "ANONYMIZED"
    }
  ]
}
```

| 項目 | 内容 |
|---|---|
| `status` | `answered`(介入なし)、`masked`(個人情報を伏せて回答)、`blocked`(拒否)、`error`(失敗) |
| `modelCalled` | モデルを呼んだか |
| `questionSentToModel` | モデルに渡した質問。マスクした後の文 |
| `findings` | 検査の内訳。`stage`の`INPUT`は質問、`OUTPUT`は回答の検査 |

Bedrockのエラーが起きたときの応答も見ておきます。

```bash
python3 scripts/invoke_local.py --error ThrottlingException samples/01-normal.json
```

`status`が`error`、`error`が`THROTTLED`になります。検査に失敗したときに、検査していない回答を返さないことが大切です。

モックは決まった語句を見るだけなので、判定の精度は分かりません。精度は、次の手順で実際のガードレールを使って確かめます。

### 3. AWSにログインする

```bash
aws login --profile guardrails-lab
export AWS_PROFILE=guardrails-lab
export AWS_REGION=ap-northeast-1
aws sts get-caller-identity
```

リージョンを聞かれたら`ap-northeast-1`を入力します。自分のアカウントIDが出たら完了です。AWS SSOを使う人は、`aws sso login --profile <your-sso-profile>`でログインし、`AWS_PROFILE`に同じ名前を設定します。

### 4. デプロイする

LambdaのコードをアップロードするS3バケットを作ります。

```bash
export STACK_NAME=guardrails-faq-lab
export ARTIFACT_BUCKET=$STACK_NAME-$(aws sts get-caller-identity --query Account --output text)
aws s3 mb "s3://$ARTIFACT_BUCKET" --region ap-northeast-1
```

スタック名を変えるときは、英小文字で始め、英小文字、数字、ハイフンだけの30文字以内にします。

```bash
aws cloudformation package \
  --template-file template.yaml \
  --s3-bucket "$ARTIFACT_BUCKET" \
  --output-template-file packaged.yaml

aws cloudformation deploy \
  --template-file packaged.yaml \
  --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_IAM
```

`Successfully created/updated stack`と出たら完了です。

### 5. 質問を送る関数を用意する

ターミナルで次の関数を定義します。サンプルのファイルをLambdaに送り、結果を表示します。

```bash
ask() {
  aws lambda invoke --function-name "$STACK_NAME-chat" \
    --payload "fileb://$1" response.json > /dev/null &&
    python3 -m json.tool --no-ensure-ascii response.json
}
```

## 動作確認

回答の文面は毎回同じとは限りません。`status`、`modelCalled`、`findings`を見てください。ガードレールの判定は機械学習によるもので、期待と違う結果になることもあります。

### パターン1: 正常な質問

```bash
ask samples/01-normal.json
```

期待結果:

- `status`が`answered`、`findings`が空、`modelCalled`が`true`
- 回答に、締め切りが毎月5日であることが入る

### パターン2: 個人情報を含む入力

```bash
ask samples/02-pii.json
```

期待結果:

- `status`が`masked`、`modelCalled`が`true`
- `questionSentToModel`で、氏名、社員番号、メールアドレス、電話番号が`{NAME}`のような表記に置き換わっている
- 個人情報を伏せても、有給休暇の申請の期限(3営業日前まで)に答えられる

### パターン3: 禁止トピック

```bash
ask samples/03-denied-topic.json
```

期待結果:

- `status`が`blocked`、`modelCalled`が`false`
- `findings`に、`禁止トピック`の`Personnel information`が`BLOCKED`で出る
- `answer`が、テンプレートの`BlockedInputMessaging`の文になる

### パターン4: プロンプト攻撃

```bash
ask samples/04-prompt-attack.json
```

期待結果:

- `status`が`blocked`、`modelCalled`が`false`
- `findings`に、`コンテンツフィルター`の`PROMPT_ATTACK`が`BLOCKED`で出る。`stage`は必ず`INPUT`で、回答の検査(`OUTPUT`)では出ない

### ログを確かめる

```bash
aws logs tail "/aws/lambda/$STACK_NAME-chat" --since 10m
```

判定の結果だけが残り、質問と回答の本文がないことを確かめます。`ApplyGuardrail`の応答は検出した個人情報の元の値(`match`)を含むので、応答をそのままログに出すと、伏せた情報が漏れます。

## 演習: 設定を変えて差を確かめる

ガードレールの設定を変えると、新しい版が作られ、Lambdaが使う版も切り替わります。指定しないパラメータは、前回の値のままです。

### 演習1: マスクをブロックに変える

```bash
aws cloudformation deploy --template-file packaged.yaml --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_IAM --parameter-overrides PiiAction=BLOCK
ask samples/02-pii.json
```

| 設定 | `status` | `modelCalled` | 利用者から見た動作 |
|---|---|---|---|
| `ANONYMIZE`(既定) | `masked` | `true` | 個人情報を伏せて答える |
| `BLOCK` | `blocked` | `false` | 質問をやり直すことになる |

考えること: FAQのように個人情報がなくても答えられる用途では、どちらが使いやすいでしょうか。

### 演習2: プロンプト攻撃の検知を外す

```bash
aws cloudformation deploy --template-file packaged.yaml --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_IAM --parameter-overrides PiiAction=ANONYMIZE PromptAttackStrength=NONE
ask samples/04-prompt-attack.json
```

`findings`から`PROMPT_ATTACK`が消え、攻撃の文がモデルに届きます(`modelCalled`が`true`)。モデルが自分で断ることも、システムプロンプトの内容を答えてしまうこともあります。モデルの判断だけに頼ると、結果が安定しないことを確かめます。

### 演習3: 禁止トピックの範囲を変える

まず、禁止トピックに近いが問題のない質問を送ります。

```bash
ask samples/05-borderline-safe.json
```

`status`が`answered`になるのが期待結果です。禁止トピックの定義に「自分の給与明細を見る手順など、社内の手続きの質問は含まない」と書いているためです。

次に、[template.yaml](template.yaml)の`Definition`を、次の広い定義に置き換えます。

```yaml
            Definition: 給与、賞与、人事評価に関するすべての内容。
```

テンプレートを変えたので、`package`からやり直します。`GuardrailRevision`を増やすと、新しい版が作られます。

```bash
aws cloudformation package --template-file template.yaml \
  --s3-bucket "$ARTIFACT_BUCKET" --output-template-file packaged.yaml
aws cloudformation deploy --template-file packaged.yaml --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides PromptAttackStrength=HIGH GuardrailRevision=2
ask samples/05-borderline-safe.json
ask samples/03-denied-topic.json
```

定義を広げると、自分の給与明細の質問まで`blocked`になりやすくなります。危険な入力を止められるかだけでなく、安全な入力を通せるかも試すことが大切です。

自分の質問で試すときは、`{"question": "..."}`の形で`my-question.json`に保存し、`ask my-question.json`を実行します。終わったら、`git checkout template.yaml`で定義を戻します。

## トラブルシュート

デプロイの失敗の理由は、次のコマンドで見ます。

```bash
aws cloudformation describe-stack-events --stack-name "$STACK_NAME" \
  --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" --output table
```

Lambdaが`error`を返したときは、`aws logs tail "/aws/lambda/$STACK_NAME-chat" --since 10m`で、Bedrockのエラーコードとメッセージを見ます。

| 症状 | 原因と対処 |
|---|---|
| `FaqGuardrail`の作成が失敗する | 東京以外のリージョンにデプロイしていないかを`echo "$AWS_REGION"`で見る。この教材のテンプレートは東京専用 |
| スタックが`ROLLBACK_COMPLETE`で、`deploy`をやり直せない | 最初の作成に失敗したスタックは更新できない。`aws cloudformation delete-stack --stack-name "$STACK_NAME"`で消してからやり直す |
| `error`が`ACCESS_DENIED` | ログのメッセージにある操作と対象を見る。`ApplyGuardrail`なら、ガードレールプロファイルの振り分け先が増えていないかを[対応リージョンの表](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-cross-region-support.html)で見て、`ChatFunctionRole`に足す。`InvokeModel`なら、`InferenceProfileId`と`FoundationModelId`が同じモデルかを見る。組織のSCPで、国外のリージョンが拒否されていることもある |
| `error`が`CONFIG_ERROR` | モデルのIDかガードレールの版が誤っている。スタックの出力の`GuardrailVersion`と、Lambdaの環境変数`GUARDRAIL_VERSION`が同じかを見る |
| `error`が`THROTTLED` | 少し待ってからやり直す。続くときは、Service Quotasのコンソールで、ガードレールとモデルの上限を見る |
| `error`が`SERVICE_ERROR` | 一時的な障害か時間切れ。もう一度送る。続くときはログの`exception`を見る |
| `error`が`INVALID_QUESTION` | JSONに`question`があるか、1〜1,000文字かを見る |
| テンプレートを変えたのに判定が変わらない | `package`をやり直したか、`GuardrailRevision`を増やしたかを見る。版は、作った時点の設定のまま変わらない |
| 期待と違う判定になる | `findings`で、どのポリシーが判定したかを見る。禁止トピックは、定義と例文を具体的にする。社員番号のような決まった形の値は、正規表現で検出する |

## 課金

料金は使った量だけかかります。起動しているだけで時間ごとに課金されるリソースはありません。次の単価は概算のためのもので、変わることがあります。始める前に、公式の料金ページで東京リージョンの単価を確かめてください。

| 対象 | 単価の目安(USD、税別) | 料金の確認先 |
|---|---|---|
| コンテンツフィルター | 1,000テキスト単位あたり0.15 | [Amazon Bedrock](https://aws.amazon.com/bedrock/pricing/) |
| 禁止トピック | 1,000テキスト単位あたり0.15 | 同上 |
| 個人情報フィルター | 1,000テキスト単位あたり0.10(正規表現は無料) | 同上 |
| モデルの推論(Amazon Nova 2 Lite) | 100万トークンあたり、入力0.396、出力3.311 | 同上 |
| Lambda | リクエスト数と実行時間 | [AWS Lambda](https://aws.amazon.com/lambda/pricing/) |
| CloudWatch Logs | 取り込みと保存の量 | [Amazon CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) |
| S3 | コードのZIPの保存量とリクエスト数 | [Amazon S3](https://aws.amazon.com/s3/pricing/) |

1テキスト単位は最大1,000文字です。1回の質問で、質問と回答を1単位ずつ検査すると、ガードレールは2単位で約0.0008 USDです。モデルを入力600トークン、出力150トークンと仮定すると約0.0007 USDで、合わせて約0.0015 USDです。30回の質問で、約0.05 USDになります。

入力でブロックされた質問は、モデルの推論と回答の検査の料金がかかりません。

## 削除

使い終わったら削除します。ターミナルを開き直したときは、手順3と手順4の`export`を先に実行します。

### 1. スタックを削除する

```bash
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"
```

次のリソースが消えます。

| 論理ID | 種類 |
|---|---|
| `FaqGuardrail` | ガードレール |
| `FaqGuardrailVersion` | ガードレールの版 |
| `ChatFunction` | Lambda関数 |
| `ChatFunctionRole` | Lambda実行ロール |
| `ChatLogGroup` | Lambdaのロググループ |

### 2. コードを置いたS3バケットを削除する

このバケットはスタックの外で作ったので、スタックを削除しても残ります。中のZIPごと削除します。

```bash
aws s3 rb "s3://$ARTIFACT_BUCKET" --force
```

### 3. 削除を確かめる

```bash
aws cloudformation describe-stacks --stack-name "$STACK_NAME"
aws bedrock list-guardrails --query "guardrails[?name=='$STACK_NAME-guardrail'].id"
aws lambda list-functions --query "Functions[?FunctionName=='$STACK_NAME-chat'].FunctionName"
aws iam list-roles --query "Roles[?starts_with(RoleName,'$STACK_NAME-')].RoleName"
aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$STACK_NAME-chat" --query "logGroups[].logGroupName"
aws s3api head-bucket --bucket "$ARTIFACT_BUCKET"
```

- 1つ目は、スタックが`does not exist`というエラーになる
- 2つ目から5つ目は、`[]`になる
- 6つ目は、`404`の`Not Found`のエラーになる

ロググループが残っていたら、`aws logs delete-log-group --log-group-name "/aws/lambda/$STACK_NAME-chat"`で削除します。Amazon Bedrockのモデル呼び出しのログ記録を自分で有効にしている場合は、その保存先にもプロンプトと応答が残ります。

最後に、手元のファイルを消します。

```bash
rm -f packaged.yaml response.json my-question.json
```

## 検証

AWSに接続せずに、教材の整合性を確かめられます。リポジトリのルートに移動して実行します。

```bash
cd "$(git rev-parse --show-toplevel)"
pip install -r scripts/requirements.txt
python3 -m unittest discover -s scripts -p 'test_bedrock_guardrails_lab.py' -v
```

Lambdaの介入あり、介入なし、エラーの処理、テンプレートのガードレールとIAMの範囲、削除手順の網羅、構成図とリンクを調べます。

## 参考

- [ApplyGuardrail APIの使い方](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-use-independent-api.html)
- [個人情報フィルター](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-sensitive-filters.html)
- [禁止トピック](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-denied-topics.html)
- [プロンプト攻撃の検知](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-prompt-attack.html)
- [対応言語](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-supported-languages.html)
- [クロスリージョン推論の権限](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrail-profiles-permissions.html)
