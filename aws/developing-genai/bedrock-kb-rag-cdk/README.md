# bedrock-kb-rag-cdk

Amazon Bedrock Knowledge BasesのRAGを、ベクトルストアにAmazon S3 Vectorsを使って、AWS CDKで作るリポジトリです。文書を固定サイズのチャンクに分けてベクトルにし、`.metadata.json`に書いた部門と公開区分で検索を絞り込みます。`Retrieve`と`RetrieveAndGenerate`のAPIで、検索結果と回答の引用(citations)を確かめます。リージョンは東京(ap-northeast-1)を使います。

## 構成

![bedrock-kb-rag-cdk の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| データソースのS3バケット | `sample-docs/`の文書と`.metadata.json`を置く。公開アクセスはすべて止める。スタックを削除すると、中のファイルごと消える |
| データソース | 上のバケットの文書を、最大300トークン、重なり20%の固定サイズのチャンクに分ける。データソースを削除すると、そこから作ったベクトルもインデックスから消える |
| 埋め込みモデル | Amazon Titan Text Embeddings V2(`amazon.titan-embed-text-v2:0`)。1024次元のfloat32のベクトルを作る |
| ベクトルバケット(S3 Vectors) | 名前は`bedrock-kb-rag-cdk-vectors`。インデックスを1つ置く |
| インデックス(S3 Vectors) | 名前は`bedrock-kb-rag-index`。1024次元、float32、コサイン距離。フィルタに使えるメタデータには1ベクトルあたりのサイズの上限があるため、Knowledge Basesが書き込むチャンクの本文(`AMAZON_BEDROCK_TEXT`)と、Knowledge Basesが管理するメタデータ(`AMAZON_BEDROCK_METADATA`)は、フィルタに使わないキーとして登録する |
| Knowledge Base | ベクトルストアに上のインデックスを使う。サービスロールのポリシーができてから作る |
| サービスロール | Amazon Bedrockが引き受ける。信頼ポリシーの条件(`aws:SourceAccount`、`aws:SourceArn`)で、このアカウントのKnowledge Baseからの引き受けだけを許可する。許可する操作は、埋め込みモデルの呼び出し、データソースのバケットの読み取り、インデックスの情報の取得とベクトルの書き込み・読み取り・削除・検索だけ |
| 回答の生成 | 検証スクリプトは、`RetrieveAndGenerate`の回答の生成にClaude Haiku 4.5を日本の推論プロファイル(`jp.anthropic.claude-haiku-4-5-20251001-v1:0`)で使う。リクエストは東京か大阪のリージョンで処理される |

`sample-docs/`には、架空の会社の規程を3つ置いている。

| 文書 | `department` | `confidentiality` |
|---|---|---|
| `security-remote-access.md`(リモートアクセスのセキュリティ基準) | `security` | `internal` |
| `hr-remote-work.md`(在宅勤務規程) | `hr` | `internal` |
| `hr-leave-policy.md`(休暇制度) | `hr` | `public` |

`npm test`は、インデックスの次元数・距離・フィルタに使わないキー、Knowledge BaseがS3 Vectorsを使うこととロールのポリシーの後に作られること、データソースのチャンキングの設定、サービスロールの信頼ポリシーと許可する操作、3つの出力値を確かめる。

## 前提

- AWSアカウントと、管理者権限でログインできるAWS CLIのプロファイル
- Node.js 20以上
- AWS CLI v2の2.32.0以上(`aws login`と`aws s3vectors`のコマンドを使う)
- Anthropicのモデルの初回利用のフォーム(ユースケースの申請)を、このアカウントか組織の管理アカウントで提出してあること。まだなら、Amazon Bedrockのコンソールの[Model catalog]でClaude Haiku 4.5を選んでプレイグラウンドで開き、表示されるフォームを提出する
- Git

## 手順

以降のコマンドは、すべて1つのターミナルで、リポジトリのディレクトリから実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/aws/developing-genai/bedrock-kb-rag-cdk
```

### 2. AWSにログインする

`aws login`でログインする。リージョンを聞かれたら`ap-northeast-1`を入力する。

```bash
aws login --profile kb-rag-handson
export AWS_PROFILE=kb-rag-handson
export AWS_REGION=ap-northeast-1
aws sts get-caller-identity
```

`aws sts get-caller-identity`の結果に自分のアカウントIDが出たら完了。このハンズオンのCDK CLI(2.1149.0)と、検証スクリプトが使うAWS SDK for JavaScript v3は、`aws login`の認証情報をそのまま読む。ターミナルを開き直したときは、2つの`export`をもう一度実行する。

AWS SSOを使う人は、上のコマンドの1行目を`aws sso login --profile <your-sso-profile>`に、2行目の`kb-rag-handson`を`<your-sso-profile>`に置き換えて実行する。

### 3. デプロイする

```bash
npm install
npx cdk bootstrap   # このアカウントとリージョンで初めてCDKを使うときだけ
npx cdk deploy
```

- 作られるIAMロールとポリシーの一覧が出て`Do you wish to deploy these changes? (y/n)`と聞かれる。`y`を入力する
- 終わると、次の3つの値が出る。次の手順のスクリプトはこれらの値をCloudFormationから読むので、写さなくてよい

  ```
  BedrockKbRagStack.DataSourceId = XXXXXXXXXX
  BedrockKbRagStack.DocsBucketName = bedrockkbragstack-docsbucket...
  BedrockKbRagStack.KnowledgeBaseId = XXXXXXXXXX
  ```

### 4. 文書を同期して検索する

```bash
npm run verify
```

検証スクリプト`scripts/verify-rag-filter.mjs`は、次の順に動く。

1. `sample-docs/`の文書と`.metadata.json`を、データソースのバケットにアップロードする
2. `StartIngestionJob`でデータソースを同期し、状態が`COMPLETE`になるまで10秒ごとに表示する
3. 質問「在宅勤務をするときに守ることは何ですか?」で、フィルタなしの`Retrieve`を呼ぶ。部門を問わず、質問に近いチャンクが返る
4. `department`が`security`に等しい(`equals`)フィルタを付けて、`Retrieve`を呼ぶ。`security-remote-access.md`のチャンクだけが返る
5. 同じフィルタで`RetrieveAndGenerate`を呼び、回答と、回答の部分ごとの引用(根拠のチャンクとS3のURI)を表示する

`.metadata.json`は、文書と同じ場所に、文書のファイル名の後ろに`.metadata.json`を付けた名前で置く。

```json
{
  "metadataAttributes": {
    "department": "security",
    "confidentiality": "internal"
  }
}
```

公開区分で絞るときは、環境変数でフィルタのキーと値を変える。同期が済んでいれば、`SKIP_INGEST=1`でアップロードと同期を飛ばせる。

```bash
FILTER_KEY=confidentiality FILTER_VALUE=public SKIP_INGEST=1 npm run verify
```

`confidentiality`が`public`の文書は`hr-leave-policy.md`だけなので、フィルタを付けた検索では、質問との近さにかかわらずこの文書のチャンクだけが返る。質問は`QUERY`、回答を生成するモデルは`GENERATION_MODEL_ID`(モデルIDか推論プロファイルのID)で変えられる。

## うまくいかないとき

- 手順4の`RetrieveAndGenerate`で`AccessDeniedException`が出るときは、Anthropicの初回利用のフォームが未提出か、提出後の処理が終わっていない。前提にあるフォームを提出し、しばらく待ってから`SKIP_INGEST=1 npm run verify`を実行する
- 同期が`FAILED`で終わるときは、スクリプトが表示する理由を見る。独自のメタデータ(`.metadata.json`に書くもの)がKnowledge BasesとS3 Vectorsの組み合わせでの上限(1つのベクトルにつき1 KB・35個のキー)を超えているときは、`.metadata.json`のキーを減らす
- スタックが見つからないというエラーが出るときは、`AWS_PROFILE`と`AWS_REGION`が、デプロイしたときと同じかを見る

## 削除

このスタックでは主に、S3 Vectorsとデータソースのバケットの保存料金、S3 Vectorsへの書き込みと検索の料金、モデルを呼んだ分の料金がかかる。S3 Vectorsには時間単位の固定料金がないので、使わない間にかかるのは保存料金だけになる。ベクトルストアにOpenSearch Serverlessの従来型(Classic)のコレクションを使うと、検索しない時間も最低限のOCU(OpenSearch Compute Unit)の料金がかかる。使い終わったら削除する。

```bash
npx cdk destroy
```

確認を求められたら`y`を入力する。Knowledge Base、データソース、インデックス、ベクトルバケット、サービスロール、データソースのバケットが消える。データソースのバケットの中のファイルと、インデックスの中のベクトルも一緒に消える。

ベクトルバケットが消えたかを確かめる。何も表示されなければ消えている。

```bash
aws s3vectors list-vector-buckets --prefix bedrock-kb-rag-cdk --query 'vectorBuckets[].vectorBucketName' --output text
```

`bedrock-kb-rag-cdk-vectors`が表示されたときは、スタックの削除が途中で止まっている。ベクトルバケットは中のインデックスが残っていると消せないので、次のコマンドで名前を表示し、1つずつ削除する。その後、もう一度`npx cdk destroy`を実行する(CloudFormationがベクトルバケットを消す)。

```bash
aws s3vectors list-indexes --vector-bucket-name bedrock-kb-rag-cdk-vectors --query 'indexes[].indexName' --output text
aws s3vectors delete-index --vector-bucket-name bedrock-kb-rag-cdk-vectors --index-name <表示された名前>
```

データソースのバケットの中身を消すLambda関数(CDKが作る)のロググループは、削除されずに残る。次のコマンドで名前を表示し、削除する。

```bash
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/BedrockKbRagStack- --query 'logGroups[].logGroupName' --output text
aws logs delete-log-group --log-group-name <表示された名前>
```

`npx cdk bootstrap`が作る`CDKToolkit`スタック(S3バケットとECRリポジトリを含む)は、`npx cdk destroy`では消えない。ほかのCDKのハンズオンでも使うので、残してよい。

## 改善の候補

| 候補 | 理由 |
|---|---|
| チャンキングを階層チャンキングにする | 小さいチャンクで検索し、結果は親の大きいチャンクに置き換えて返すので、回答に周りの文脈を渡せる。チャンキングの方式はデータソースを作った後に変えられないため、データソースを作り直す。S3 Vectorsでは親子のチャンクの関係がフィルタに使わないメタデータとして保存されるので、トークン数を大きくするとメタデータのサイズの上限を超えることがある |
| 本文の語の一致でも探したいときは、ハイブリッド検索に対応したベクトルストアを使う | S3 Vectorsでは、Knowledge Basesはベクトルの近さだけで検索する(セマンティック検索)。ベクトルと本文の語の両方で探すハイブリッド検索に対応するのは、Amazon RDS(Aurora)、OpenSearch Serverless、MongoDB Atlasのベクトルストアだけ。S3 Vectorsは問い合わせの少ない用途で料金を抑えるのに向く |
| リランカーのモデルを足す | 今はベクトルの近さの順に返す。Amazon Rerank 1.0とCohere Rerank 3.5は東京で使える。`Retrieve`の`vectorSearchConfiguration`の`rerankingConfiguration`で指定すると、取った結果が質問との関連の強さで並べ替えられる。リランカーは問い合わせごとに料金がかかる |
| Amazon Bedrock Guardrailsのコンテキストに基づくチェック(contextual grounding check)を付ける | 今は、検索したチャンクに根拠のない回答も、そのまま返る。`RetrieveAndGenerate`の`generationConfiguration`にガードレールを指定すると、根拠のない回答や質問と関係のない回答を止められる。日本語の文書にはStandard階層を使う(Standard階層は、ガードレールのクロスリージョン推論が必要で、東京で使える)。Classic階層は英語・フランス語・スペイン語だけに対応する |
