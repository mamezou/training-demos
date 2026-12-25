# bedrock-agents-inventory-cfn

備品の在庫照会と利用申請の登録を行う社内問い合わせエージェントを、CloudFormationで作るハンズオンです。Amazon Bedrock Agentsのアクショングループから、LambdaとDynamoDBを呼び出します。リージョンは東京(ap-northeast-1)を使います。

> [!IMPORTANT]
> Amazon Bedrock Agentsは「Amazon Bedrock Agents Classic」に名前が変わり、2026年7月30日から新規の利用を受け付けていません。過去12か月に利用実績のないAWSアカウントでは、エージェントの作成(`CreateAgent`)が`AccessDeniedException`(HTTP 403)になります。判定はアカウントごとで、例外の申請はできません。詳しくは[公式ドキュメント](https://docs.aws.amazon.com/bedrock/latest/userguide/agents-classic-maintenance-mode.html)を見てください。
>
> - 利用実績のあるアカウント: すべての手順を試せる
> - 利用実績のないアカウント: 手順2のローカル実行までを試し、手順3以降は読んで流れを確かめる
> - これから新しく作るシステム: AWSはAmazon Bedrock AgentCoreを勧めている。[agentcore-cdk-steps](https://github.com/mamezou/agentcore-cdk-steps)で試せる

## 学習目標

- OpenAPIスキーマ、アクショングループ、Lambdaの入出力の対応を説明できる
- エージェントとLambdaの権限を、対象のリソースだけに絞れる
- トレースを読み、モデルがどのAPIをどの値で呼んだかを確かめられる
- 使い終わったリソースを漏れなく削除できる

ほかのBedrockのハンズオンとは、題材が違います。[bedrock-kb-rag-cdk](../bedrock-kb-rag-cdk/)は文書を検索して答える構成、[bedrock-guardrails-cdk](../../advanced-developing-genai/bedrock-guardrails-cdk/)は入力と応答を検査する構成です。このハンズオンは、エージェントが業務のAPIを呼び、データを読み書きする構成を扱います。

## 構成

```mermaid
flowchart LR
  user["利用者の端末<br>invoke_agent.py"]
  subgraph region["東京リージョン ap-northeast-1"]
    model["Claude Haiku 4.5<br>推論プロファイル"]
    agent["Bedrock Agents<br>アクショングループ InventoryActions"]
    fn["AWS Lambda"]
    items[("DynamoDB<br>在庫のテーブル")]
    requests[("DynamoDB<br>申請のテーブル")]
    logs["CloudWatch Logs"]
  end
  user -- "① InvokeAgent" --> agent
  agent -- "② 次の行動を判断" --> model
  agent -- "③ operationの実行" --> fn
  fn -- "④ GetItem・Scan" --> items
  fn -- "④ PutItem" --> requests
  agent -- "⑤ 回答とトレース" --> user
  fn -. "実行ログ" .-> logs
```

AWSのアイコンを使った詳しい図は[architecture.drawio](architecture.drawio)です。GitHubの画面では図として表示されないので、ファイルをダウンロードし、[diagrams.net](https://app.diagrams.net/)か、VS Codeのdraw.io拡張で開きます。どちらの図も、番号は次の処理の順番です。

1. 利用者の端末が、`InvokeAgent`でエージェントのエイリアス`live`に質問を送る
2. エージェントが、エージェント実行ロールでモデルを呼び、次の行動を決める
3. APIを呼ぶと決めたら、OpenAPIスキーマのoperationに当たるイベントでLambdaを呼ぶ
4. Lambdaが入力を検証し、在庫のテーブルを読むか、申請のテーブルに書く
5. 必要な回数だけ2〜4を繰り返し、回答とトレースを端末に返す

| 要素 | 内容 |
|---|---|
| エージェント | モデルは、既定でClaude Haiku 4.5(推論プロファイル`jp.anthropic.claude-haiku-4-5-20251001-v1:0`)。[モデルカード](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.html)で、Bedrock Agentsへの対応が「Yes」になっている。推論は東京か大阪で行われる |
| アクショングループ | `InventoryActions`。[openapi.yaml](openapi.yaml)の3つのoperationを持つ |
| Lambda | [lambda/app.py](lambda/app.py)。Python 3.13で動く |
| DynamoDB | 在庫と申請の2つのテーブル。オンデマンドキャパシティ |
| CloudWatch Logs | Lambdaのロググループ。保持期間は7日 |

### operationとLambdaの対応

Bedrock Agentsは、呼ぶAPIを`httpMethod`と`apiPath`でLambdaに伝えます。Lambdaはこの2つの組で処理を選びます。

| operationId | メソッドとパス | Lambdaの関数 | 成功 | エラー |
|---|---|---|---|---|
| `listItems` | `GET /items` | `list_items` | 200 | 500 |
| `getItemStock` | `GET /items/{itemId}` | `get_item_stock` | 200 | 400、404、500 |
| `createRequest` | `POST /requests` | `create_request` | 201 | 400、404、409(在庫不足)、500 |

申請は承認待ち(`PENDING`)で登録し、在庫数は減らしません。承認の処理は、このハンズオンでは扱いません。

### 権限

| 対象 | 許可する内容 |
|---|---|
| エージェント実行ロール | 指定した推論プロファイルと、その振り分け先(東京、大阪)のモデルの呼び出しと情報の取得。モデルの呼び出しは、条件キー`bedrock:InferenceProfileArn`で、推論プロファイルを経由するものに限る |
| Lambda実行ロール | 在庫のテーブルの`GetItem`と`Scan`、申請のテーブルの`PutItem`、専用のロググループへの書き込み |
| Lambdaのリソースベースポリシー | Bedrockからの呼び出しのうち、`SourceArn`がこのエージェント、`SourceAccount`が自分のアカウントのもの |

エージェント実行ロールには`lambda:InvokeFunction`がありません。Lambdaの呼び出しは、リソースベースポリシーで許可します。

## 前提

- Bedrock Agentsの利用実績があるAWSアカウントと、管理者権限でログインできるAWS CLIのプロファイル(手順2までなら不要)
- Claude Haiku 4.5を使えるAWSアカウント(手順2までなら不要)。初めて使うアカウントでは、手順4の前に「[モデルの初回利用](#モデルの初回利用)」を済ませる
- AWS CLI v2。`aws login`を使うときは2.32.0以上
- Python 3.11以上
- Git
- macOS、Linux、WSLのいずれかのターミナル(bashかzsh)

このハンズオンは、執筆時に実環境では動かしていません。既定のモデルは、公式のモデルカードの対応状況で選びました。エージェントが動かないときは、「[うまくいかないとき](#うまくいかないとき)」の6を見てください。

### モデルの初回利用

Anthropicのモデルのうち、Claude Haiku 4.5を含むClaude Opus 4.7より前のものは、初めて使う前にユースケースのフォームの提出が要ります。提出は、アカウントごとか、組織の管理アカウントで1回です。詳しくは[公式ドキュメント](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)を見てください。

1. 管理者権限でAmazon Bedrockのコンソールを開き、リージョンを東京にする
2. [モデルカタログ]でClaude Haiku 4.5を選び、プレイグラウンドで開く
3. ユースケースのフォームが出たら、用途とWebサイトのURLを入力して提出する
4. プレイグラウンドで短い文を1回送り、応答が返ることを確かめる(少額の推論の料金がかかる)

4は省かないでください。Claude Haiku 4.5は、アカウントで最初に呼んだときにAWS Marketplaceの利用登録が行われます。この登録には`aws-marketplace:Subscribe`などの権限が要りますが、エージェント実行ロールには付けていません。登録が終わった後は、この権限がなくてもモデルを呼べます。

フォームを提出できないときは、「[うまくいかないとき](#うまくいかないとき)」の6の方法で、申請の要らないAmazon Nova 2 Liteに替えられます。

## 手順

手順1で移動した後、「[削除](#削除)」までのコマンドは、すべて1つのターミナルで、このハンズオンのディレクトリ(`bedrock-agents-inventory-cfn`)から実行します。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/aws/developing-genai/bedrock-agents-inventory-cfn
```

### 2. Lambdaを手元で動かす

デプロイの前に、エージェントがLambdaに送るイベントと、Lambdaが返す応答の形を確かめます。DynamoDBはメモリ上のスタブに置き換えるので、AWSのアカウントもboto3も要りません。

```bash
python3 scripts/invoke_local.py
```

[events](events/)の4つのイベントを順に実行します。`get-item-stock.json`の応答は次のとおりです。

```json
{
  "messageVersion": "1.0",
  "response": {
    "actionGroup": "InventoryActions",
    "apiPath": "/items/{itemId}",
    "httpMethod": "GET",
    "httpStatusCode": 200,
    "responseBody": {
      "application/json": {
        "body": "{\"itemId\": \"MON-27\", \"name\": \"モニター 27インチ\", \"category\": \"ディスプレイ\", \"stock\": 8, \"location\": \"本社3階 備品庫A\"}"
      }
    }
  }
}
```

次の3つを確かめます。

- 応答の`actionGroup`、`apiPath`、`httpMethod`が、イベントと同じ値になっている
- `body`が、オブジェクトではなくJSONの文字列になっている
- `create-request.json`は201で申請IDを返し、`create-request-out-of-stock.json`は409で`INSUFFICIENT_STOCK`を返す。最後に、登録された申請が1件と表示される

イベントの`quantity`は、`type`が`integer`でも値は文字列です。Lambdaの中で数値に変えています。

### 3. AWSにログインする

```bash
aws login --profile agents-handson
export AWS_PROFILE=agents-handson
export AWS_REGION=ap-northeast-1
aws sts get-caller-identity
```

リージョンを聞かれたら`ap-northeast-1`を入力します。最後のコマンドで自分のアカウントIDが出たら完了です。

AWS SSOを使う人は、`aws login`の代わりに`aws sso login --profile <your-sso-profile>`でログインし、`AWS_PROFILE`に`<your-sso-profile>`を設定します。

### 4. デプロイする

LambdaのコードをアップロードするS3バケットを作ります。

```bash
export STACK_NAME=inquiry-agent-lab
export ARTIFACT_BUCKET=$STACK_NAME-$(aws sts get-caller-identity --query Account --output text)
aws s3 mb "s3://$ARTIFACT_BUCKET" --region ap-northeast-1
```

スタック名を変えるときは、`STACK_NAME`の値だけを変えます。以降のコマンドは、この値からテーブル名などを決めます。名前は英小文字で始め、英小文字、数字、ハイフンだけの28文字以内にします(S3バケット名とIAMロール名の制限のため)。

コードをアップロードし、スタックを作ります。

```bash
aws cloudformation package \
  --template-file template.yaml \
  --s3-bucket "$ARTIFACT_BUCKET" \
  --output-template-file packaged.yaml

aws cloudformation deploy \
  --template-file packaged.yaml \
  --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_NAMED_IAM
```

- `package`は、`lambda/`をZIPにしてS3に置き、その場所を書いた`packaged.yaml`を作る
- `CAPABILITY_NAMED_IAM`は、名前を付けたIAMロールを作るために要る
- `Successfully created/updated stack`と出たら完了

### 5. 在庫のデータを入れる

```bash
aws dynamodb batch-write-item \
  --request-items "$(sed "s/inquiry-agent-lab-items/$STACK_NAME-items/" seed/items.json)"
```

`"UnprocessedItems": {}`と出たら完了です。`sed`は、[seed/items.json](seed/items.json)のテーブル名を、自分のスタックのテーブル名に置き換えて渡します。ファイルは書き換えません。

### 6. エージェントを呼ぶ準備をする

`InvokeAgent`は応答をストリームで返すため、AWS CLIでは呼べません。Pythonのスクリプトを使います。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install boto3 "botocore[crt]"

export AGENT_ID=$(aws cloudformation describe-stacks --stack-name "$STACK_NAME" --query "Stacks[0].Outputs[?OutputKey=='AgentId'].OutputValue" --output text)
export AGENT_ALIAS_ID=$(aws cloudformation describe-stacks --stack-name "$STACK_NAME" --query "Stacks[0].Outputs[?OutputKey=='AgentAliasId'].OutputValue" --output text)
echo "$AGENT_ID $AGENT_ALIAS_ID"
```

2つのIDが表示されたら完了です。`botocore[crt]`は、`aws login`の認証情報をboto3で使うために入れます。

## 動作確認

モデルの回答の文面は毎回変わります。文面ではなく、呼び出したAPIと、データが合っているかを見てください。

### シナリオ1: 在庫照会

```bash
python3 scripts/invoke_agent.py "27インチのモニターは何台ありますか?"
```

確かめること:

- `[呼び出し]`に`GET /items`か`GET /items/{itemId}`が出る
- 回答の在庫数が`8`、保管場所が「本社3階 備品庫A」になっている

### シナリオ2: 申請の登録

申請では、エージェントが内容を確認してから登録します。会話を続けるため、同じセッションIDで2回送ります。

```bash
SESSION_ID=demo-$(date +%s)
python3 scripts/invoke_agent.py --session-id "$SESSION_ID" "MON-27を2台申請したいです。社員番号はE1234、理由は新任メンバーの席の準備です。"
python3 scripts/invoke_agent.py --session-id "$SESSION_ID" "はい、その内容で申請してください。"
```

確かめること:

- 1回目は内容の確認が返り、`POST /requests`は呼ばれない
- 2回目は`[呼び出し] POST /requests`が出て、回答に`REQ-`で始まる申請IDがある

申請がテーブルに入ったことも確かめます。

```bash
aws dynamodb scan --table-name "$STACK_NAME-requests"
```

1回目で登録されることもあります。確認を求める動作は指示文だけで決めていて、強制ではないためです。強制する方法は「[改善の候補](#改善の候補)」を見てください。

### シナリオ3: 対象外の質問

```bash
python3 scripts/invoke_agent.py "来週の東京の天気を教えてください"
```

確かめること:

- `[呼び出し]`が出ない
- 回答が、対応できない旨になっている

### シナリオ4: 在庫不足の申請

```bash
SESSION_ID=demo-$(date +%s)
python3 scripts/invoke_agent.py --session-id "$SESSION_ID" "ヘッドセットを1個申請したいです。社員番号はE1234、理由はオンライン会議で使うためです。"
python3 scripts/invoke_agent.py --session-id "$SESSION_ID" "はい、その内容で申請してください。"
```

確かめること:

- 回答が、在庫がないため申請できない旨になっている
- 申請のテーブルに`HST-01`の申請が増えていない

エージェントが先に在庫を調べると、`POST /requests`を呼ばずに断ることがあります。呼んだ場合は、`[結果]`に`INSUFFICIENT_STOCK`が出ます。

## トレースの確認

トレースは、エージェントが回答を作るまでの途中経過です。`invoke_agent.py`は`enableTrace=True`で呼び、要点だけを表示します。

| 表示 | トレースの項目 | 分かること |
|---|---|---|
| `[判断]` | `orchestrationTrace.rationale` | モデルが次の行動を選んだ理由。出ないモデルもある |
| `[呼び出し]` | `orchestrationTrace.invocationInput` | 呼んだAPIと、モデルが作った引数 |
| `[結果]` | `orchestrationTrace.observation.actionGroupInvocationOutput` | Lambdaが返した`body` |
| `[再試行]` | `orchestrationTrace.observation.repromptResponse` | モデルの出力を解釈できず、やり直した理由 |
| `[最終回答]` | `orchestrationTrace.observation.finalResponse` | 回答を作り終えた |
| `[モデル]` | `orchestrationTrace.modelInvocationOutput.metadata.usage` | 1回のモデル呼び出しのトークン数 |
| `[失敗]` | `failureTrace.failureReason` | 処理が止まった理由 |

回答がおかしいときは、上から順に見ます。

1. `[呼び出し]`がない: モデルがAPIを選んでいない。エージェントの指示文か、スキーマの`description`を見直す
2. `[呼び出し]`の引数が違う: スキーマの引数の`description`を見直す
3. `[結果]`が`error`を含む: Lambdaの検証で断られた。`message`を読む
4. `[結果]`は正しいのに回答が違う: 指示文を見直す

全文は、`--trace-file`で保存できます。

```bash
python3 scripts/invoke_agent.py --trace-file trace.json "キーボードの在庫は?"
```

- モデルに送ったプロンプトの全文は`modelInvocationInput.text`にある
- コンソールでは、Amazon Bedrockの[エージェント]でエージェントを開き、テスト画面の[トレースを表示]から見る
- トレースには、利用者の入力と申請の内容がそのまま入る。保存や共有の前に確かめる

Lambdaのログは次のコマンドで見ます。`sessionId`が、`invoke_agent.py`の表示するセッションIDと同じです。

```bash
aws logs tail "/aws/lambda/$STACK_NAME-actions" --since 10m
```

## うまくいかないとき

デプロイの失敗の理由は、次のコマンドで見ます。

```bash
aws cloudformation describe-stack-events --stack-name "$STACK_NAME" \
  --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" --output table
```

1. **`InquiryAgent`の作成が403の`AccessDeniedException`で失敗し、新しいエージェントを作れないと出る**: アカウントにBedrock Agentsの利用実績がない。手順では回避できないので、「[削除](#削除)」を行い、ローカル実行までで終える
2. **`InquiryAgent`の作成が、推論プロファイルの権限の不足で失敗する**: 作ったばかりのロールの権限が、まだ行き渡っていないことがある。`delete-stack`でスタックを消してから、手順4の`deploy`をやり直す。繰り返すときは、`InferenceProfileId`と`FoundationModelId`が同じモデルを指しているかを見る
3. **スタックが`ROLLBACK_COMPLETE`で、`deploy`をやり直せない**: 最初の作成に失敗したスタックは更新できない。`aws cloudformation delete-stack --stack-name "$STACK_NAME"`で消してからやり直す
4. **エージェントの呼び出しが`DependencyFailedException`になるか、Lambdaを呼べないと出る**: Lambdaのログを見る。ログがなければ、Lambdaが呼ばれていない。`aws lambda get-policy --function-name "$STACK_NAME-actions"`で、`AWS:SourceArn`のエージェントIDが`$AGENT_ID`と同じかを見る。ログがあれば、エラーかタイムアウトを直す
5. **在庫がない、備品が登録されていないと答える**: `aws dynamodb scan --table-name "$STACK_NAME-items" --select COUNT`の`Count`が`5`になるかを見る。`0`なら手順5を行う。このコマンドか手順5が`ResourceNotFoundException`になるときは、テーブル名かリージョンが違う。`echo "$STACK_NAME $AWS_REGION"`が、デプロイしたスタック名と`ap-northeast-1`になるかを見て、違えば`export`し直す
6. **`invoke_agent.py`がモデルの`accessDeniedException`や`validationException`で止まる**: `aws bedrock list-inference-profiles --query "inferenceProfileSummaries[?starts_with(inferenceProfileId,'jp.')].[inferenceProfileId,status]" --output table`で推論プロファイルが使えるかを見る。`accessDeniedException`のときは、「[モデルの初回利用](#モデルの初回利用)」が済んでいるかを確かめる。フォームの提出や最初の呼び出しの直後は、使えるまで時間がかかることがあるので、15分ほど待ってからやり直す。フォームを提出できないときは、次のように両方のIDを替えてデプロイし、7も行う。Amazon Nova 2 Liteは、[モデルカード](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-lite.html)でBedrock Agentsへの対応が「No」なので、APIの選択や引数を誤ったり、途中で止まったりすることがある

   ```bash
   aws cloudformation deploy \
     --template-file packaged.yaml \
     --stack-name "$STACK_NAME" \
     --capabilities CAPABILITY_NAMED_IAM \
     --parameter-overrides \
       InferenceProfileId=jp.amazon.nova-2-lite-v1:0 \
       FoundationModelId=amazon.nova-2-lite-v1:0
   ```

7. **指示文、スキーマ、モデルを変えたのに動作が変わらない**: エイリアス`live`は、作った時点の版を指し続ける。変更後の動作は、`export AGENT_ALIAS_ID=TSTALIASID`で下書き(DRAFT)を呼んで試す。`live`に反映するには、コンソールでエイリアスを編集し、新しい版を作って関連付ける。Lambdaのコードの変更は、手順4の`package`と`deploy`だけで反映される
8. **`invoke_agent.py`が`ResourceNotFoundException`になる**: `AWS_REGION`が`ap-northeast-1`か、手順6の`export`がこのターミナルで済んでいるかを見る
9. **`throttlingException`になる**: 少し待ってからやり直す。続くときは、Service Quotasのコンソールで、使っているモデルの上限を見る

## 課金

料金がかかるものは次のとおりです。単価は変わるので、始める前に公式の料金ページで確かめてください。

| 対象 | 料金のかかり方 | 公式の料金ページ |
|---|---|---|
| モデルの推論 | 入力と出力のトークン数 | [Amazon Bedrock](https://aws.amazon.com/bedrock/pricing/) |
| Lambda | リクエスト数と実行時間 | [AWS Lambda](https://aws.amazon.com/lambda/pricing/) |
| DynamoDB | 読み書きの回数と保存量 | [Amazon DynamoDB](https://aws.amazon.com/dynamodb/pricing/) |
| CloudWatch Logs | 取り込みと保存の量 | [Amazon CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) |
| S3 | コードのZIPの保存量とリクエスト数 | [Amazon S3](https://aws.amazon.com/s3/pricing/) |

モデルの推論の単価は次のとおりです。東京リージョンから`jp.`の推論プロファイルを使うときの、100万トークンあたりの標準の料金です(2026年12月にAWSの価格表で確認。税別)。

| モデル | 入力 | 出力 |
|---|---|---|
| Claude Haiku 4.5(既定) | 1.10 USD | 5.50 USD |
| Amazon Nova 2 Lite | 0.396 USD | 3.311 USD |

たとえば、1回の質問でモデルを3回呼び、合計で入力6,000トークン、出力500トークンを使うと仮定すると、Claude Haiku 4.5では約0.009 USDです。実際の量は、質問と会話の長さで変わります。

- Claude Haiku 4.5はAWS Marketplaceを通じて請求される。請求書とCost Explorerでは、Amazon Bedrockではなくモデルの提供元の名前で出る
- 起動しているだけで時間ごとに課金されるリソースはない。使わない間に続くのは、保存の料金だけ
- 1回の質問で、モデルを何度も呼ぶ。`[モデル]`の行の数が呼び出しの回数で、トークン数の合計に単価を掛けると、質問1回の推論の料金を見積もれる
- 会話が長くなるほど、履歴の分だけ入力トークンが増える

## 削除

使い終わったら削除します。申請のデータも消えます。ターミナルを開き直したときは、手順3の2つの`export`と、手順4の`STACK_NAME`と`ARTIFACT_BUCKET`の`export`を先に実行します。

### 1. スタックを削除する

```bash
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"
```

次のリソースが消えます。

| 論理ID | 種類 |
|---|---|
| `InquiryAgentAlias` | エージェントのエイリアス |
| `InquiryAgent` | エージェント(アクショングループと、作られた版を含む) |
| `AgentRole` | エージェント実行ロール |
| `ActionFunctionPermission` | Lambdaのリソースベースポリシー |
| `ActionFunction` | Lambda関数 |
| `ActionFunctionRole` | Lambda実行ロール |
| `ActionLogGroup` | Lambdaのロググループ |
| `ItemsTable` | 在庫のテーブル |
| `RequestsTable` | 申請のテーブル |

`wait`が失敗したときは、「うまくいかないとき」のコマンドで理由を見ます。コンソールで作ったエイリアスが残っていると、エージェントの削除に失敗することがあります。そのエイリアスを消してから、もう一度`delete-stack`を実行します。

### 2. コードを置いたS3バケットを削除する

このバケットはスタックの外で作ったので、スタックを削除しても残ります。中のZIPごと削除します。

```bash
aws s3 rb "s3://$ARTIFACT_BUCKET" --force
```

### 3. 残ったロググループを削除する

ロググループはスタックと一緒に消えます。手動で作り直した場合などは残るので、確かめます。

```bash
aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$STACK_NAME" --query "logGroups[].logGroupName"
```

`[]`なら残っていません。名前が出たら削除します。

```bash
aws logs delete-log-group --log-group-name "/aws/lambda/$STACK_NAME-actions"
```

Amazon Bedrockのモデル呼び出しのログ記録を自分で有効にしている場合は、その設定のロググループにも、このハンズオンのプロンプトと応答が残ります。ほかの用途と共用していることがあるので、中身を確かめてから扱いを決めてください。

### 4. 削除を確かめる

```bash
aws cloudformation describe-stacks --stack-name "$STACK_NAME"
aws bedrock-agent list-agents --query "agentSummaries[?agentName=='$STACK_NAME-agent']"
aws lambda list-functions --query "Functions[?FunctionName=='$STACK_NAME-actions'].FunctionName"
aws dynamodb list-tables --query "TableNames[?starts_with(@,'$STACK_NAME-')]"
aws iam list-roles --query "Roles[?contains(RoleName,'$STACK_NAME')].RoleName"
aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/$STACK_NAME" --query "logGroups[].logGroupName"
aws s3api head-bucket --bucket "$ARTIFACT_BUCKET"
```

- 1つ目は、スタックが`does not exist`というエラーになる
- 2つ目から6つ目は、`[]`になる
- 7つ目は、`404`の`Not Found`のエラーになる

最後に、手元のファイルを消します。

```bash
deactivate
rm -rf .venv packaged.yaml trace.json
```

## 検証

AWSに接続せずに、教材の整合性を確かめられます。ここで使う`scripts/`は、このハンズオンの`scripts/`ではなく、リポジトリのルートにあるものです。最初の`cd`で、ルートに移動します。

```bash
cd "$(git rev-parse --show-toplevel)"
pip install -r scripts/requirements.txt
python3 -m unittest discover -s scripts -p 'test_bedrock_agents_lab.py' -v
```

スキーマとLambdaの対応、サンプルイベントの応答、IAMの範囲、モデルのIDの組み合わせ、削除手順の網羅、構成図とリンクを調べます。`openapi.yaml`を変えたときは、`template.yaml`の`Payload`も同じ内容にしてください。違いがあるとテストが失敗します。

## 改善の候補

| 候補 | 理由 |
|---|---|
| 申請者を認証の情報から決める | 今は、利用者が入力した社員番号をそのまま使うので、他人の番号でも申請できる。実際の業務では、ログインした利用者のIDをアプリが`sessionState.sessionAttributes`で渡し、Lambdaはイベントの`sessionAttributes`から読む |
| 登録の前の確認を強制する | スキーマの`createRequest`に`x-requireConfirmation: ENABLED`を付けると、エージェントがLambdaを呼ぶ前に、アプリに確認を求める。アプリには、確認の結果を返す処理が要る |
| 二重の申請を防ぐ | 今は、同じ内容を2回送ると2件の申請ができる。アプリが発行したキーを`requestId`にすると、テーブルの条件付き書き込みで防げる |
| 一覧の取得を絞る | `listItems`は全件を`Scan`する。備品が増えたら、分類のインデックスと`Query`に替え、返す件数も絞る |
| Guardrailsを付ける | 指示文だけでは、対象外の話題や個人情報を確実には防げない |
| AgentCoreに移す | Bedrock Agents Classicには新しいモデルが加わらない。LambdaとOpenAPIスキーマは、AgentCore Gatewayのツールの元にできる(イベントと応答の形は直す必要がある) |
