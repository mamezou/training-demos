# ruleset-dependency-review-tf

検証用のパブリックリポジトリを新規作成し、Dependabot alerts、シークレットスキャンとプッシュプロテクション、Dependency Reviewワークフロー、必須ステータスチェック付きRuleset、`production`環境のデプロイ保護を、Terraformで一括設定するハンズオンです。パブリックリポジトリならGitHub Freeプランの個人アカウントでも追加料金なしでGHASの機能を試せます。GH-500(GitHub Advanced Security)とGH-200(GitHub Actions)の両方で使えます。

## 構成

![ruleset-dependency-review-tf の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| 検証用リポジトリ(`github_repository`) | `visibility = "public"`で新規作成するサンドボックス。`auto_init`で`main`ブランチを作る。Dependabot alertsは`github_repository_vulnerability_alerts`リソースで有効化する。`security_and_analysis`でシークレットスキャンとプッシュプロテクションを有効化(パブリックリポジトリではAdvanced Securityは常に有効なので`advanced_security`は指定しない) |
| `SECURITY.md`(`github_repository_file`) | 脆弱性報告ポリシー。リポジトリの[Security and quality]タブに表示される |
| `.github/dependabot.yml` | `npm`と`github-actions`の2エコシステムを週次チェック。`groups`で更新を1つのPRにまとめ、`open-pull-requests-limit`で同時に開くPRを5件に制限 |
| `.github/workflows/dependency-review.yml` | PRの依存関係の差分を検査するワークフロー。`high`以上の脆弱性または`GPL-3.0`・`AGPL-3.0`ライセンスのパッケージが追加されると失敗する。アクションはフル長40文字のコミットSHAで固定し、`permissions`は`contents: read`と`pull-requests: write`の最小限 |
| `production`環境(`github_repository_environment`) | デプロイブランチポリシーを「保護ブランチのみ」に設定し、環境シークレットへのアクセスをブランチ経路で絞る。変数で必須レビュアーを追加できる(GH-200の承認ゲート検証用) |
| Ruleset(`github_repository_ruleset`) | `~DEFAULT_BRANCH`対象・`enforcement = "active"`。ブランチ削除禁止、フォースプッシュ禁止、プルリクエスト必須、`dependency-review`ステータスチェックをマージの必須条件にする |

## 前提

- GitHubの個人アカウント(Freeプランでよい)
- **Fine-grained personal access token**(classic PATではなく)。GitHubの[Settings] > [Developer settings] > [Personal access tokens] > [Fine-grained tokens]から発行し、権限は必要最小限の以下だけにする
  - Repository access: **All repositories**(これから作るリポジトリにも効くようにするため)
  - Repository permissions:
    - **Administration: Read and write**(リポジトリの作成、Ruleset、セキュリティ設定用)
    - **Contents: Read and write**(SECURITY.mdやワークフローファイルのコミット用)
    - **Environments: Read and write**(`production`環境の作成用)
    - **Pull requests: Read and write**(`gh pr create`の実行用)
    - **Workflows: Read and write**(`.github/workflows/`配下のファイルはこの権限がないとpushできない)
    - Metadata: Read(権限を付けると自動的に付与される)
- 手元のPCに以下が入っていること
  - Terraform 1.6以上
  - Git
  - GitHub CLI(`gh`。確認手順で使う。なくてもブラウザだけで進められる)

## 手順

以降のコマンドは、すべて1つのターミナルで、リポジトリのディレクトリから実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/github/gh500/ruleset-dependency-review-tf
```

### 2. トークンを環境変数に入れる

発行したFine-grained PATを`GITHUB_TOKEN`に入れる。

```bash
export GITHUB_TOKEN=github_pat_xxxxxxxxxxxx
```

### 3. デプロイする

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

`Enter a value:`と聞かれたら`yes`を入力する。出力に`repository_url`が表示されたら完了。このURLが検証用サンドボックスリポジトリになる。

### 4. 設定を確かめる

ブラウザで`<repository_urlの値>`を開き、以下を見る。

- **[Settings] > [Advanced Security]**: Secret scanningとPush protectionがEnabledになっている
- **[Settings] > [Rules] > [Rulesets]**: `default-branch-protection`がActiveで、Restrict deletions・Block force pushes・Require a pull request before merging・Require status checks to pass before merging(`dependency-review`)が入っている
- **[Settings] > [Environments]**: `production`環境があり、Deployment branchesが「Protected branches only」になっている
- **[Security and quality]タブ**: [Security policy]にSECURITY.mdのポリシーが表示される(Dependabot alertsはデフォルトブランチの依存が対象のため、このハンズオンでは0件)

### 5. ブロックされる挙動を確かめる

検証用リポジトリをcloneして、わざとブロックされる変更を試す。

```bash
git clone <repository_urlの値>
cd <リポジトリ名>
```

#### 5-1. デフォルトブランチへの直接push・削除・フォースプッシュの禁止

```bash
echo "# test" >> README.md
git add README.md && git commit -m "test direct push"
git push origin main        # 「Changes must be made through a pull request」で拒否される
git push origin --delete main  # ブランチ削除も拒否される
```

#### 5-2. 脆弱な依存・GPLライセンスの依存をPRで追加してブロックさせる

```bash
git switch -c add-vulnerable-dep
cat > package.json <<'EOF'
{
  "name": "vulnerable-sample",
  "version": "1.0.0",
  "dependencies": {
    "lodash": "4.17.20",
    "ffmpeg-static": "5.2.0"
  }
}
EOF
git add package.json && git commit -m "add dependencies"
git push -u origin add-vulnerable-dep
gh pr create --fill
```

`lodash@4.17.20`には`high`の既知の脆弱性(CVE-2021-23337)があり、`ffmpeg-static`は`GPL-3.0`ライセンス。PRのチェックで`dependency-review`が失敗し、Rulesetが必須チェックを要求するためマージボタンが押せないことを確かめる。失敗したPRのコメントに、検出された脆弱性とライセンスの一覧が投稿される。

#### 5-3. ダミーシークレットのpushをプッシュプロテクションにブロックさせる

GitHub PAT形式のダミー文字列をファイルに書いてブランチにpushする(本物のトークンは使わないこと)。

```bash
echo "TOKEN=ghp_$(openssl rand -base64 36 | tr -dc 'a-zA-Z0-9' | head -c 36)" > config.env
git add config.env && git commit -m "add dummy secret"
git push                    # Push protectionがシークレットを検出してpushを拒否する
```

`push declined due to secret scanning`のようなエラーが返り、pushがブロックされることを確かめる。

## うまくいかないとき

- `terraform apply`が`403 Resource not accessible by personal access token`で失敗するときは、PATの権限を見直す。よくある抜けはWorkflows(ワークフローファイルのpushに必要)とEnvironments
- PRで`dependency-review`チェックが`Expected — Waiting for status to be reported`のまま止まるときは、ワークフローが起動していない。リポジトリに`.github/workflows/dependency-review.yml`があるか、PRのベースブランチが`main`かを見る。Rulesetの必須チェックのcontext名はワークフローの**ジョブ名**(`dependency-review`)と一致している必要がある
- `git push`がRulesetではなく別の理由で失敗するときは、`gh api repos/<owner>/<repo>/rulesets`でルールセットの一覧を見て、意図しない既存のルールセットが効いていないかを見る
- プッシュプロテクションが反応しないときは、文字列がサポート対象のシークレットパターンに合っているかを見る。`ghp_`+36文字の英数字はGitHub PATとして検出される

## 削除

検証用リポジトリに料金はかからないが、使い終わったらリポジトリごと削除する。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。Terraform管理下のリポジトリ自体が消えるため、Settings画面やファイルも含めて綺麗に消える。削除されたことは次のコマンドが`404 Not Found`を返すことで確かめられる。

```bash
gh api repos/$(gh api user --jq .login)/lab-gh500-dependency-review
```

最後に、[Settings] > [Developer settings] > [Personal access tokens] > [Fine-grained tokens]で、発行したトークンを削除する。

## 改善の候補

| 候補 | 理由 |
|---|---|
| アクションのSHA固定を組織ポリシーで強制する | このハンズオンはDependency Reviewをフル長40文字のコミットSHAで固定しているが、ほかのアクションやほかのワークフローに同じ方針を徹底するには、Organization設定の「Require actions to be pinned to a full length commit SHA」を使うと宣言だけで強制できる |
| 組織レベルのSecurity configurationsで設定を一括強制する | リポジトリごとの`security_and_analysis`設定では漏れが出る。OrganizationのCode security configurationsを使うと、Dependabot・シークレットスキャン・プッシュプロテクションを組織全体・新規リポジトリにデフォルト適用し、Enforced設定で変更を防げる |
| プッシュプロテクションをDelegated bypassにする | 今は検出されるとpushが単にブロックされるだけ。組織でDelegated bypassを有効にすると、開発者がバイパスを申請し、指定したレビュアーが理由を見て許可・却下する運用にできる |
| 必須レビュアーを実際に設定する | `environment_reviewer_ids`にユーザーIDを入れると、`environment: production`を参照するジョブが承認待ちで止まる挙動(GH-200の本番デプロイ承認ゲート)を試せる。自分のIDは`gh api user --jq .id`で調べられる |
| 承認レビュー数を1以上にする | `required_approving_review_count`は1人演習用に0にしてある(自分のPRは自分で承認できないため)。複数人の演習では1にしてCODEOWNERSや最終push承認のルールと組み合わせる |
| CodeQLのcode scanningワークフローを足す | GH-500のcode scanningの題材として、`.github/workflows/codeql.yml`を追加しPR時の静的解析も必須チェックにできる |
