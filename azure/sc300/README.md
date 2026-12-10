# SC-300のデモの構成図とハンズオン

SC-300(Microsoft Identity and Access Administrator)の授業で見せるデモと、自分の検証用テナントで試せるハンズオンをまとめました。授業の後の見返しや試験前の動作確認に使ってください。

## 自分のテナントで試せるハンズオン

自分のMicrosoft Entraテナント(開発用・検証用テナント推奨)で試せるTerraformのハンズオンです。手順は各フォルダのREADMEにあります。手元のPCにツールを入れなくても、ブラウザのAzure Cloud Shellだけでそのまま動かせます。すべてMicrosoft Entraの無料枠またはP1/P2の30日試用枠で動き、Azureリソースの時間課金はかかりません。使い終わったら削除してください。

| モジュール | ハンズオン | 内容 | 所要時間の目安 |
|---|---|---|---|
| 3 | [oidc-federation-tf](oidc-federation-tf/) | クライアントシークレットを発行せず、GitHub ActionsのOIDCトークンでEntra IDとフェデレーション認証するアプリ登録とサービスプリンシパルを作ります。`environment`指定時の`subject`変化も確かめます。 | 10〜15分 |
| 2 | [ca-auth-strength-tf](ca-auth-strength-tf/) | 緊急アクセス除外グループ、パブリックIPの名前付き場所、フィッシング耐性MFA限定のカスタム認証強度、4時間再認証、レガシ認証ブロックの条件付きアクセスをレポート専用モードで作ります。What Ifで複数ポリシーの合成を確かめます。 | 15〜20分 |
| 1・4 | [au-access-package-tf](au-access-package-tf/) | 部署属性の動的セキュリティグループ、東京支社の管理単位(AU)に限定したヘルプデスク管理者委任、承認必須・30日有効期限付きのエンタイトルメント管理アクセスパッケージを作ります。 | 20〜25分 |

## 授業で見せるデモのポイント

### モジュール1・管理単位(AU)のスコープ委任と動的グループ(Day 1)

管理単位(Administrative Unit)を作成し、ヘルプデスク管理者ロールをテナント全体ではなく特定の管理単位だけにスコープして割り当てます。管理単位の中のユーザーはパスワードをリセットでき、外のユーザーは操作できないことを比べます。あわせて、部署属性(`department -eq "Security-SOC"`)による動的メンバーシップルールの「ルールの検証」画面を確認します。

![管理単位とアクセスパッケージの構成図](au-access-package-tf/architecture.png)

参考: [Microsoft Entra ID の管理単位](https://learn.microsoft.com/entra/identity/role-based-access-control/administrative-units)、[グループの動的メンバーシップのルール](https://learn.microsoft.com/entra/identity/users/groups-dynamic-membership)

### モジュール2・条件付きアクセスとカスタム認証強度のWhat If評価(Day 2)

FIDO2セキュリティキー(パスキー)、Windows Hello for Business、証明書ベースMFAだけを許可するカスタム認証強度を作り、特権ロール向けの条件付きアクセスに設定します。レガシ認証ブロックのポリシーと並べてWhat Ifツールを実行し、複数ポリシーが同時に一致したときはすべての許可制御のANDになり、ブロックが常に最優先されることを確かめます。

![条件付きアクセスとカスタム認証強度の構成図](ca-auth-strength-tf/architecture.png)

参考: [Microsoft Entra の認証強度](https://learn.microsoft.com/entra/identity/authentication/concept-authentication-strengths)、[条件付きアクセスの What If ツール](https://learn.microsoft.com/entra/identity/conditional-access/troubleshoot-conditional-access-what-if)

### モジュール3・アプリ登録とエンタープライズアプリの分離・OIDCフェデレーション(Day 3)

同じクライアントIDを持つ「アプリの登録(Application Object)」と「エンタープライズアプリケーション(Service Principal)」の2つの画面を見比べます。フェデレーション資格情報はアプリの登録側に置き、ユーザー割り当て必須設定や条件付きアクセスはエンタープライズアプリ側に付くことを確かめます。

![OIDCフェデレーションの構成図](oidc-federation-tf/architecture.png)

参考: [Microsoft Entra ID のアプリケーション オブジェクトとサービス プリンシパル オブジェクト](https://learn.microsoft.com/entra/identity-platform/app-objects-and-service-principals)、[外部 ID プロバイダーを信頼するようにアプリを構成する](https://learn.microsoft.com/entra/workload-id/workload-identity-federation-create-trust)

### モジュール4・エンタイトルメント管理のアクセスパッケージ(Day 4)

カタログを作成してセキュリティグループをリソースとして登録し、承認ステージと30日の有効期限を持つアクセスパッケージを作ります。My Accessポータル(`myaccess.microsoft.com`)から業務上の理由を入力して申請し、承認後にメンバーシップが付与される流れを確かめます。

参考: [エンタイトルメント管理とは](https://learn.microsoft.com/entra/id-governance/entitlement-management-overview)
