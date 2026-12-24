# oidc-aws-deploy

GitHub ActionsからOIDCでAWSに認証し、静的サイトをS3へデプロイするハンズオンです。AWSの長期アクセスキーは、GitHubに一切登録しません。デプロイに成功したら、許可していないブランチからの認証が拒否されることを確かめ、IAMの信頼ポリシーをCopilotにレビューさせます。

GH-300(GitHub Copilot)の「AIの出力を検証する」練習の題材です。GitHub ActionsとOIDCそのものは、GH-200の範囲にあたります。

## 構成

```mermaid
sequenceDiagram
    participant Dev as 受講者
    participant GHA as GitHub Actions
    participant OIDC as GitHubのOIDC発行元
    participant STS as AWS STS / IAM
    participant S3 as Amazon S3
    Dev->>GHA: ① mainへpush
    OIDC->>GHA: ② OIDCトークン(sub、aud)
    GHA->>STS: ③ AssumeRoleWithWebIdentity
    STS->>STS: ④ 信頼ポリシーとsub、audを照合
    STS->>GHA: ⑤ 一時的な認証情報(15分)
    GHA->>S3: ⑥ aws s3 sync
    Dev->>S3: ⑦ ブラウザで表示
```

配置を含む構成図は[architecture.drawio](architecture.drawio)にあります。[draw.io](https://app.diagrams.net/)で開いてください。

| 要素 | 内容 |
|---|---|
| OIDCプロバイダー(`aws_iam_openid_connect_provider`) | GitHubが発行したトークンをAWSが検証するための設定。同じURLのものは、1つのAWSアカウントに1つだけ作れる |
| IAMロール(`aws_iam_role`) | 信頼ポリシーで`aud`と`sub`を`StringEquals`で照合する。指定したリポジトリの`main`ブランチのジョブだけが引き受けられる |
| ロールの権限(`aws_iam_role_policy`) | このバケットの一覧、書き込み、削除だけ |
| S3バケット(`aws_s3_bucket`) | 静的ウェブサイトホスティング。中のファイルは**インターネットに公開される** |
| [sample-repo/deploy.yml](sample-repo/deploy.yml) | デプロイ用のワークフロー。手順5で自分のリポジトリにコピーする |
| [sample-repo/site/index.html](sample-repo/site/index.html) | デプロイするページ |

## 課金の目安

| 対象 | 料金 |
|---|---|
| IAM、OIDCプロバイダー、STS | 無料 |
| S3 | 保存量、リクエスト数、転送量に応じて課金。数KBのファイルを数回デプロイして見るだけなら、通常は1円未満 |
| GitHub Actions | プライベートリポジトリでは、プランに含まれる無料枠の実行時間を使う。このハンズオンで使うのは数分 |

サイトは公開されるので、放置すると第三者のアクセスでも料金が発生します。使い終わったら[削除](#削除)してください。最新の料金は[S3の料金](https://aws.amazon.com/jp/s3/pricing/)と[GitHub Actionsの課金](https://docs.github.com/ja/billing/concepts/product-billing/github-actions)で確認してください。

## 前提

- 検証用のAWSアカウント。IAMのロールとOIDCプロバイダー、S3バケットを作成、削除できる権限があること
- GitHubの個人アカウント(Freeプランでよい)。名前に`_`が入る企業管理のアカウント(Enterprise Managed Users)は対象外
- 手順8だけ、GitHub Copilot(Copilot Freeでよい)
- 手元のPCに以下が入っていること
  - Terraform 1.6以上
  - AWS CLI v2(検証用アカウントの認証を設定済み)
  - Git
  - GitHub CLI(`gh`)

## 手順

コマンドはBashで、すべて同じターミナルで実行してください。

### 1. クローンしてログインを確かめる

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/github/gh300/oidc-aws-deploy
export LAB_DIR="$PWD"

aws sts get-caller-identity
gh auth login
gh auth refresh -h github.com -s workflow,delete_repo
gh auth setup-git
```

`get-caller-identity`に表示されたアカウントが、検証用のものであることを確かめます。`workflow`はワークフローファイルのpushに、`delete_repo`は最後の片付けに使う権限です。

### 2. デプロイ用のリポジトリを作る

信頼ポリシーにリポジトリの数値IDを使うため、先にリポジトリを作ります。

```bash
export GH_OWNER="$(gh api user --jq .login)"
export GH_REPO="lab-gh300-oidc-deploy"
gh repo create "$GH_OWNER/$GH_REPO" --private
```

### 3. AWS側を作る

GitHubのOIDCプロバイダーが、AWSアカウントにすでにあるかを調べます。

```bash
aws iam list-open-id-connect-providers --output text \
  --query "OpenIDConnectProviderList[?ends_with(Arn, '/token.actions.githubusercontent.com')].Arn"
```

ARNが表示されれば「ある」、何も表示されなければ「ない」です。どちらの場合もコマンドは正常終了(終了コード0)します。エラーが表示された場合は判定できていないので、AWSの認証と権限を見直してください。

次に、自分の値を入れた`terraform.tfvars`を作ります。

```bash
cat > terraform.tfvars <<EOF
github_owner    = "$GH_OWNER"
github_owner_id = "$(gh api "repos/$GH_OWNER/$GH_REPO" --jq .owner.id)"
github_repo     = "$GH_REPO"
github_repo_id  = "$(gh api "repos/$GH_OWNER/$GH_REPO" --jq .id)"
EOF
cat terraform.tfvars
```

最初のコマンドで**ARNが表示された場合だけ**、既存のプロバイダーを使う設定を足します。

```bash
echo 'create_oidc_provider = false' >> terraform.tfvars
```

作成します。`Enter a value:`と聞かれたら、内容を確かめて`yes`を入力します。

```bash
terraform init
terraform apply
```

AWSプロバイダーの版は、`versions.tf`で6.x系に制限しています。`terraform init`を実行すると、選ばれた版が`.terraform.lock.hcl`に記録されます。このファイルは受講者ごとに作られるので、Gitでは管理しません。

`role_arn`、`bucket_name`、`website_url`、`expected_subject`などが表示されたら完了です。`expected_subject`は次の形になります。

```text
repo:octo-org@123456/lab-gh300-oidc-deploy@456789:ref:refs/heads/main
```

2026年7月15日以降に作ったリポジトリでは、`sub`に所有者とリポジトリの数値IDが入ります。ネットの記事でよく見る`repo:octo-org/octo-repo:ref:refs/heads/main`は、それより前からの形式です。詳しくは[GitHubの変更のお知らせ](https://github.blog/changelog/2026-04-23-immutable-subject-claims-for-github-actions-oidc-tokens)と[OIDCのリファレンス](https://docs.github.com/en/actions/reference/security/oidc)を参照してください。

### 4. リポジトリに変数を登録する

登録するのはロールのARN、リージョン、バケット名だけです。アクセスキーは登録しません。

```bash
gh variable set AWS_ROLE_ARN --repo "$GH_OWNER/$GH_REPO" --body "$(terraform output -raw role_arn)"
gh variable set AWS_REGION --repo "$GH_OWNER/$GH_REPO" --body "$(terraform output -raw aws_region)"
gh variable set S3_BUCKET --repo "$GH_OWNER/$GH_REPO" --body "$(terraform output -raw bucket_name)"
```

### 5. ワークフローとサイトをpushする

`training-demos`の外に、デプロイ用リポジトリをクローンします。

```bash
export WORK_DIR="$HOME/$GH_REPO"
git clone "https://github.com/$GH_OWNER/$GH_REPO.git" "$WORK_DIR"
cd "$WORK_DIR"

mkdir -p .github/workflows
cp "$LAB_DIR/sample-repo/deploy.yml" .github/workflows/deploy.yml
cp -r "$LAB_DIR/sample-repo/site" .

git add .
git commit -m "Add site and OIDC deploy workflow"
git branch -M main
git push -u origin main
```

ワークフローでは、アクションをコミットSHAで固定しています。SHAがコメントの版と一致することは、次のコマンドで確かめられます。

```bash
gh api repos/actions/checkout/commits/v6.1.0 --jq .sha
gh api repos/aws-actions/configure-aws-credentials/commits/v6.2.4 --jq .sha
```

### 6. デプロイの成功を確かめる

pushの数秒後に、いまpushしたコミットの実行IDを取得します。

```bash
RUN_ID="$(gh run list --workflow deploy.yml --branch main --commit "$(git rev-parse HEAD)" --limit 1 --json databaseId --jq '.[0].databaseId // empty')"
echo "RUN_ID=$RUN_ID"
```

`RUN_ID=`の後が空なら、まだ実行が登録されていません。数秒待って、もう一度取得してください。IDが表示されたら、その実行を終わるまで追跡し、結果を見ます。

```bash
gh run watch "$RUN_ID"
gh run view "$RUN_ID"
```

成功したら、サイトに記録されたコミットと手元のコミットを比べます。2つのSHAが同じなら、デプロイは成功です。

```bash
SITE_URL="$(terraform -chdir="$LAB_DIR" output -raw website_url)"
curl -s "$SITE_URL/version.json"
git rev-parse HEAD
echo "$SITE_URL"
```

最後のURLをブラウザで開き、「デプロイできました」とコミットのSHAが表示されることも確かめます。

長期アクセスキーを登録していないことは、次のコマンドが何も表示しないことで確かめられます。

```bash
gh secret list --repo "$GH_OWNER/$GH_REPO"
```

### 7. 許可していないブランチが拒否されることを確かめる

同じワークフローを、`main`以外のブランチで実行します。

```bash
git switch -c oidc-deny-test
git push -u origin oidc-deny-test
gh workflow run deploy.yml --ref oidc-deny-test
```

数秒待ってから、`oidc-deny-test`ブランチの実行IDを取得します。空なら、手順6と同じように取得し直します。

```bash
DENY_RUN_ID="$(gh run list --workflow deploy.yml --branch oidc-deny-test --limit 1 --json databaseId --jq '.[0].databaseId // empty')"
echo "DENY_RUN_ID=$DENY_RUN_ID"
```

IDが表示されたら、その実行を追跡し、ログを見ます。

```bash
gh run watch "$DENY_RUN_ID"
gh run view "$DENY_RUN_ID" --log
```

このワークフローは**失敗するのが正しい結果**です。ログで次の2点を確かめます。

- `sub`の末尾が`refs/heads/oidc-deny-test`になっている
- 「OIDCでAWSに認証する」が`Not authorized to perform sts:AssumeRoleWithWebIdentity`で失敗している

確認できたら`main`に戻ります。

```bash
git switch main
```

### 8. 信頼ポリシーをCopilotにレビューさせ、回答を検証する

エディターで[main.tf](main.tf)を開き、Copilot Chatに次のように聞きます。アカウントIDを含む`terraform.tfstate`や、トークンは渡さないでください。

```text
main.tfのIAMロールの信頼ポリシーをレビューしてください。
- 引き受けられるのは、どのリポジトリのどのブランチのジョブですか
- subの条件をStringLikeの「repo:所有者名/*」に変えると、何が起きますか
- 改善案があれば、根拠になる公式ドキュメントも示してください
```

回答をそのまま採用せず、次の表で確かめます。

| 確認すること | 正しい内容 | 確かめる方法 |
|---|---|---|
| 許可の範囲 | 1つのリポジトリの`main`ブランチだけ | 手順6の成功と手順7の失敗 |
| `sub`の形式 | 新しいリポジトリでは数値IDが入る。IDのない旧形式への「修正」は誤り | 手順6のログの`sub`と`expected_subject`の比較 |
| ワイルドカードの影響 | 旧形式の`sub`なら、その所有者の全リポジトリと全ブランチに許可が広がる。新形式の`sub`には`所有者名/`の並びがないため一致せず、認証に失敗する | [OIDCのリファレンス](https://docs.github.com/en/actions/reference/security/oidc) |
| 提案の根拠 | 示されたURLが実在し、提案と同じことが書いてある | リンク先を自分で読む |

Copilotの回答は毎回変わります。学習データが古いと、旧形式の`sub`や長期アクセスキーを使う方法を勧めることがあります。

## うまくいかないとき

### トークンと認証

| 症状 | 原因と対処 |
|---|---|
| `ACTIONS_ID_TOKEN_REQUEST_URL`がない、または`Credentials could not be loaded` | ワークフローに`permissions`の`id-token: write`があるかを見る。フォークからのPRでは付与されない |
| `main`なのに`Not authorized to perform sts:AssumeRoleWithWebIdentity` | ログの`sub`と`terraform -chdir="$LAB_DIR" output -raw expected_subject`を比べる。大文字と小文字も区別される |
| ログの`sub`に`@`と数値IDがない | 旧形式のリポジトリ。`terraform.tfvars`に`use_immutable_subject = false`を足して`terraform apply`する |
| ログの`sub`が`environment:`で終わる | ジョブに`environment`を指定すると、`sub`のブランチの部分が環境名に置き換わる。指定を外すか、信頼ポリシーを合わせる |
| `No OpenIDConnect provider found in your account` | 手順3の`apply`が終わっているか、`AWS_ROLE_ARN`が同じAWSアカウントのものかを見る |

### 権限

| 症状 | 原因と対処 |
|---|---|
| `apply`が`EntityAlreadyExists`で失敗する | OIDCプロバイダーがすでにある。`terraform.tfvars`に`create_oidc_provider = false`を足して、もう一度`apply`する |
| `apply`の`PutBucketPolicy`が`AccessDenied`になる | アカウント全体か組織のS3ブロックパブリックアクセスが有効。ほかのバケットも守っている設定なので外さず、別の検証用アカウントを使う |
| `aws s3 sync`が`AccessDenied`になる | 変数`S3_BUCKET`が`terraform output -raw bucket_name`と同じかを見る。ロールはこのバケットにしか書き込めない |
| `git push`が`workflow` scopeのエラーで拒否される | `gh auth refresh -h github.com -s workflow`と`gh auth setup-git`を実行してからpushし直す |

### サイトの表示とCORS

| 症状 | 原因と対処 |
|---|---|
| `404 NoSuchKey`になる | まだデプロイされていない。`gh run list`でワークフローの成功を確かめる |
| `403 AccessDenied`になる | バケットポリシーがない。`terraform apply`をやり直す |
| ブラウザで接続できない | URLが`https://`になっていないかを見る。S3のウェブサイトエンドポイントは`http://`だけに対応する |
| ページにSHAの代わりに`version.jsonを読めません`と出る | `index.html`をPCから直接開くと、CORSの制限で読めない。`website_url`のURLで開く |
| 自分で足した`fetch`がCORSエラーになる | 別のオリジンを読んでいる。サイト内のファイルなら相対パスにする。別のバケットなら、**読まれる側**のバケットにCORSを設定する。このサイト自体にはCORSの設定は要らない |

## 削除

削除の確認に使う名前を控えてから、AWSのリソースを削除します。確認を求められたら`yes`を入力します。バケットの中のファイルも一緒に消えます。

```bash
cd "$LAB_DIR"
BUCKET="$(terraform output -raw bucket_name)"
ROLE="$(terraform output -raw role_name)"
terraform destroy
```

このハンズオンで作ったOIDCプロバイダーを、後からほかのロールでも使い始めた場合は、`destroy`の前に`terraform state rm 'aws_iam_openid_connect_provider.github[0]'`を実行すると残せます。`create_oidc_provider = false`にした場合、既存のプロバイダーは削除されません。

削除されたことを確かめます。

```bash
terraform state list                      # 何も表示されない
aws s3api head-bucket --bucket "$BUCKET"  # 404 が返る
aws iam get-role --role-name "$ROLE"      # NoSuchEntity が返る
```

手順3でARNが表示されなかった(このハンズオンでOIDCプロバイダーを作った)場合は、プロバイダーも消えたことを確かめます。何も表示されなければ削除されています。

```bash
aws iam list-open-id-connect-providers --output text \
  --query "OpenIDConnectProviderList[?ends_with(Arn, '/token.actions.githubusercontent.com')].Arn"
```

`terraform state list`で何も表示されないことを確かめたら、手元に残ったTerraformのファイルを削除します。`terraform.tfstate*`と`terraform.tfvars`にはAWSアカウントIDやリポジトリのIDが入っています。

```bash
cd "${LAB_DIR:?}"
rm -rf -- .terraform .terraform.lock.hcl terraform.tfstate terraform.tfstate.* terraform.tfvars
```

次に、デプロイ用のリポジトリと手元のクローンを削除します。まず、削除する対象を表示します。

```bash
echo "リポジトリ: ${GH_OWNER:?}/${GH_REPO:?}"
echo "クローン: ${WORK_DIR:?}"
```

どちらも、手順2で作ったリポジトリと手順5で作ったクローンであることを確かめてから実行してください。変数が空の場合は、エラーになって削除は行われません。

```bash
gh repo delete "${GH_OWNER:?}/${GH_REPO:?}"
rm -rf -- "${WORK_DIR:?}"
```

ターミナルを開き直した場合は、`LAB_DIR`、`GH_OWNER`、`GH_REPO`、`WORK_DIR`を手順1、2、5のとおりに設定し直してから実行します。手順2でリポジトリ名を変えた場合は、`GH_REPO`にその名前を入れます。`terraform.tfstate`は`destroy`が終わるまで消さないでください。

最後に、`gh`に足したリポジトリの削除権限を外します。

```bash
gh auth refresh -h github.com -r delete_repo
```

## 改善の候補

| 候補 | 理由 |
|---|---|
| CloudFrontとOACで配信する | バケットを非公開のままにでき、HTTPSも使える。本番のサイトではこちらを選ぶ |
| `environment`と承認を組み合わせる | 承認を通ったジョブだけにデプロイを許可できる。`sub`が環境名に変わるので、信頼ポリシーと、環境側のデプロイ元ブランチの制限も合わせて設定する |
| アクションの更新をDependabotに任せる | SHAで固定すると自動では更新されない。`github-actions`の更新PRを受け取ると、固定したまま新しい版に追従できる |
