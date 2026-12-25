# Developing Generative AI Applications on AWSのデモの構成図とハンズオン

Developing Generative AI Applications on AWSのデモの構成図と、自分のアカウントで試せるハンズオンのリポジトリをまとめました。授業の後の見返しに使ってください。

## デモの構成図

### デモ01・モデル比較(モジュール2)

同じプロンプトを、Claude Sonnet 4.5、Claude Haiku 4.5、Amazon Nova Pro、Amazon Nova Liteの4つのモデルへ、Converse APIで並列に送ります。モデルを替えても呼び出し方は同じで、変わるのはモデルIDだけです。

![モデル比較の構成図](diagrams/d01-model-comparison.png)

### Knowledge BasesとS3 Vectorsによるメタデータ絞り込みRAG(モジュール5・bedrock-kb-rag-cdk)

データソース用のS3バケットから文書と`.metadata.json`を取り込んでS3 Vectorsのインデックスへ格納する同期経路と、`Retrieve`・`RetrieveAndGenerate`で部門や公開区分のフィルタをかけて回答と引用(citations)を返す検索・生成経路を比べます。

![bedrock-kb-rag-cdkの構成図](bedrock-kb-rag-cdk/architecture.png)

### デモ05・Tool Use(モジュール9)

モデルがツールを選び、アプリがそのツールを実行して結果をモデルへ返すループです。応答のstopReasonが`tool_use`の間はツールの実行を繰り返し、`end_turn`になると最終回答が返ります。

![Tool Useの構成図](diagrams/d05-tool-use.png)

### Bedrock AgentsとLambdaによる社内問い合わせエージェント(モジュール9・10、bedrock-agents-inventory-cfn)

Bedrock Agentsが、アクショングループのOpenAPIスキーマをもとにLambdaを呼び、DynamoDBの備品の在庫照会と申請の登録を行います。デモ05でアプリが行うツールの実行の繰り返しを、エージェントに任せる構成です。簡略図は[bedrock-agents-inventory-cfnのREADME](bedrock-agents-inventory-cfn/README.md)で見られます。詳しい図は[architecture.drawio](bedrock-agents-inventory-cfn/architecture.drawio)をダウンロードし、[diagrams.net](https://app.diagrams.net/)などで開いてください。

### デモ06・Agent動作の可視化(モジュール10)

旅行プランナーのエージェントについて、モデルの判断とツールの呼び出しをステップごとに表示します。構成はデモ05と同じで、Converse APIとアプリ内のツールを往復します。図は[デモ05の構成図](diagrams/d05-tool-use.png)を見てください。

### デモ07・Multi-Agent(モジュール10以降)

リサーチャー、ライター、レビュアー、エディターの4つのエージェントを順に動かします。各エージェントは前のエージェントの出力を受け取り、役割ごとのsystem promptを付けて同じモデルを呼びます。

![Multi-Agentの構成図](diagrams/d07-multi-agent.png)

### 構成図がないデモ

デモ02(プロンプト技術の比較)は、デモ01と同じConverse APIの呼び出しで、プロンプトだけを替えます。デモ03(チャンキング比較)は、手元のPythonだけで動き、AWSを呼びません。

## 自分のアカウントで試せるハンズオン

自分のAWSアカウントで試せるハンズオンとリポジトリです。作ったリソースには料金がかかります。使い終わったら削除してください。

| モジュール | ハンズオン / リポジトリ | 内容 |
|---|---|---|
| 5 | [bedrock-kb-rag-cdk](bedrock-kb-rag-cdk/) | CDK(TypeScript)でAmazon S3 VectorsをベクトルストアにしたBedrock Knowledge Basesを作り、`.metadata.json`による検索フィルタと`Retrieve`・`RetrieveAndGenerate`の引用(citations)を確かめます。 |
| 9・10 | [bedrock-agents-inventory-cfn](bedrock-agents-inventory-cfn/) | CloudFormationでBedrock Agents、Lambda、DynamoDBを作り、備品の在庫照会と申請の登録を行うエージェントの動作をトレースで確かめます。Bedrock Agentsの利用実績がないアカウントでは、Lambdaのローカル実行だけを試せます。 |
| 9・10 | [agentcore-cdk-steps](https://github.com/mamezou/agentcore-cdk-steps) | AgentCore RuntimeとReactのフロントエンドを、CDKで段階的にデプロイします。ブランチごとに、基本構成からTool Use、Code Interpreter、Memory、Browserへ進みます。 |
