# GH-500・GH-200のデモの構成図とハンズオン

GH-500(GitHub Advanced Security)とGH-200(GitHub Actions)の授業で見せるデモと、自分のGitHubアカウントで試せるハンズオンをまとめました。授業の後の見返しや試験前の動作確認に使ってください。

## 自分のアカウントで試せるハンズオン

個人のGitHubアカウントの無料枠で試せるTerraformのハンズオンです。手順は各フォルダのREADMEにあります。GHASの機能(Dependabot・シークレットスキャン・プッシュプロテクション)やRulesets、Environment保護は、パブリックリポジトリならGitHub Freeプランでも追加料金なしで使えます。検証用のサンドボックスリポジトリをTerraformで新規作成して設定を流し込む構成なので、既存のリポジトリには触れません。使い終わったら`terraform destroy`でリポジトリごと削除し、発行したトークンも削除してください。

| 対象コース | ハンズオン | 内容 | 所要時間の目安 |
|---|---|---|---|
| GH-500・GH-200 | [ruleset-dependency-review-tf](ruleset-dependency-review-tf/) | 検証用のパブリックリポジトリを作り、Dependabot alerts、シークレットスキャンとプッシュプロテクション、Dependency Reviewワークフロー、必須ステータスチェック付きRuleset、`production`環境のデプロイ保護をTerraformで一括設定します。脆弱な依存やダミーシークレットをPR・pushしてブロックされる挙動を確かめます。 | 15〜20分 |

![Ruleset・Dependency Review・Push Protection・Environment保護の構成図](ruleset-dependency-review-tf/architecture.png)

## 授業で見せるデモのポイント

### パブリックリポジトリとGHASの無料枠(GH-500)

GitHub Freeプランの個人アカウントでも、パブリックリポジトリではシークレットスキャン、プッシュプロテクション、Dependabot alerts/updates、Dependency Reviewが無料で有効化できます。プライベートリポジトリで同じことをするとGHASライセンスが必要になる点を、料金ページとリポジトリの[Settings] > [Advanced Security]画面を並べて説明します。

参考: [GitHub Advanced Security について](https://docs.github.com/ja/get-started/learning-about-github/about-github-advanced-security)

### Rulesetと従来のブランチ保護ルールの違い(GH-500・GH-200)

Rulesetsはリポジトリの[Settings] > [Rules] > [Rulesets]から管理し、削除禁止・フォースプッシュ禁止・必須ステータスチェック・プルリクエスト必須を1つのルールセットにまとめて適用できます。対象ブランチは`~DEFAULT_BRANCH`のような参照名パターンで指定し、bypass actorによるバイパス許可や`evaluate`モードでの試行評価ができる点を、従来のBranch protection rulesの画面と見比べます。

参考: [リポジトリ内のブランチとタグを保護するルールセットについて](https://docs.github.com/ja/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)

### Dependency ReviewとDependabot(GH-500)

Dependency Review ActionはPRで追加・更新される依存関係の差分を検査し、既知の脆弱性や禁止ライセンスを含むパッケージが持ち込まれるのをCI段階でブロックします。Dependabot alertsが「すでに入っている依存の脆弱性を検出する」のに対し、Dependency Reviewは「これから入れようとしている依存を止める」立ち位置の違いを強調します。Rulesetの必須ステータスチェックと組み合わせることで、チェック未通過のPRをマージできない状態を作ります。

参考: [依存関係のレビューについて](https://docs.github.com/ja/code-security/supply-chain-security/understanding-your-software-supply-chain/about-dependency-review)

### シークレットスキャンとプッシュプロテクション(GH-500)

シークレットスキャンはpush済みのコミット内のシークレットを検出してアラートを出し、プッシュプロテクションはpushの時点でブロックします。ダミーのトークン文字列をpushしてブロックされる画面と、検出されたシークレットの取り扱い(取り消し・ローテーション)を説明します。`Delegated bypass`を組織で有効にすると、バイパス申請と承認のワークフローが作れる点にも触れます。

参考: [プッシュ保護について](https://docs.github.com/ja/code-security/secret-scanning/protecting-pushes-with-secret-scanning)

### Environmentのデプロイ保護(GH-200)

`environment: production`を指定したジョブは、環境に設定した必須レビュアーの承認やデプロイブランチポリシー(保護ブランチからのみデプロイ許可)を通過しないと実行されず、環境シークレットにもアクセスできません。ジョブの環境指定とリポジトリシークレット・環境シークレットのスコープの違いを、[Settings] > [Environments]画面とワークフローの実行ログで確かめます。

参考: [環境のデプロイと保護の管理](https://docs.github.com/ja/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
