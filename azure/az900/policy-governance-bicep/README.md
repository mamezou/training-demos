# policy-governance-bicep

Azure Policy・タグ・リソースロックを使って、リソース作成時のガバナンスとコンプライアンス状態の可視化を体験するAZ-900向けハンズオンです。環境はサブスクリプションスコープのBicepで作ります。

テンプレートは、必須タグをすべて付けたストレージアカウントと、学習用に一部のタグを外したストレージアカウントを作ります。Azure Policyの監査結果で「準拠」と「非準拠」の違いを見て、タグを直すと状態が変わることを確かめます。

教材・検証用の構成です。タグの標準化、承認ワークフロー、管理グループでの適用などは簡略化しているため、そのまま本番環境には使わないでください。

> 画面の名称、評価が反映されるまでの時間、コマンドの出力は、実際と異なることがあります。表示が手順と違うときは[トラブルシュート](#トラブルシュート)を見てください。

## 学習目標

- タグを使って、リソースの用途・所有者・費用の負担先を表せる
- Azure Policyの監査ポリシーが、既存リソースと新規リソースの構成を評価する流れを説明できる
- ポータルとAzure CLIで、ポリシーのコンプライアンス状態を調べられる
- リソースロックが削除を止めることを確かめ、演習後に正しい順序で解除できる
- 監査(Audit)と拒否(Deny)の違いを説明できる

## 既存の教材との関係

研修環境でタグ・ロック・ポリシーをポータルから操作する手順は、[Lab 4: タグ・ロック・ポリシー設定](../handout/lab04-governance.md)にあります。このハンズオンは、自分のサブスクリプションで同じ考え方をBicepとコンプライアンス確認まで通して練習するものです。

## 構成図

図の元データは[architecture.drawio](architecture.drawio)です。[draw.io](https://app.diagrams.net/)で開けます。次の図は、その流れを簡単にしたものです。

```mermaid
flowchart TB
  learner["受講者<br/>Azure CLI / ポータル"]
  subgraph sub["サブスクリプション"]
    definition["カスタムポリシー定義<br/>az900-required-tags-audit"]
    compliance["コンプライアンス確認<br/>NonCompliant → タグ修復 → Compliant"]
    subgraph rg["リソースグループ rg-&lt;prefix&gt;"]
      rgscope["削除対象スコープ<br/>リソースグループ rg-&lt;prefix&gt;<br/>とその中のリソース"]
      assignment["ポリシー割り当て<br/>az900tag-audit"]
      good["準拠の例<br/>stok&lt;自動生成&gt;<br/>必須タグあり"]
      bad["非準拠の例<br/>stbad&lt;自動生成&gt;<br/>owner と costCenter が無い"]
      rglock["ロック lock-rg-delete<br/>CanNotDelete<br/>手順6で作成"]
      salock["ロック lock-storage-delete<br/>CanNotDelete"]
    end
  end
  definition --> assignment
  assignment -->|① 監査| good
  assignment -->|① 監査| bad
  salock -.->|② 削除を止める| good
  rglock -.->|② 削除を止める| rgscope
  assignment -->|評価結果| compliance
  learner -->|③ 状態確認・タグ修正| compliance
  learner -->|④ 最後にロック解除と削除| rgscope
```

`<prefix>`の既定値は`az900gov`です。ストレージアカウント名は全世界で一意にする必要があるため、Bicepの`uniqueString()`から作った12文字を使い、実際の名前はデプロイ出力で確認します。図の「削除対象スコープ」は、ロックと削除の対象を示す説明用の要素で、Azure上に作られるリソースではありません。

| 要素 | 名前 | 内容 |
|---|---|---|
| リソースグループ | `rg-<prefix>` | 演習用リソースをまとめる。`environment`、`owner`、`costCenter`などのタグ付き |
| カスタムポリシー定義 | `az900-required-tags-audit` | `environment`、`owner`、`costCenter`のいずれかが無いリソースを`Audit`で非準拠にする。サブスクリプションに残るため、最後に個別に削除する |
| ポリシー割り当て | `az900tag-audit` | カスタムポリシー定義をリソースグループのスコープに適用する |
| 準拠のストレージアカウント | `stok<自動生成>` | 必須タグがすべてある例。Blobやファイルは置かない |
| 非準拠のストレージアカウント | `stbad<自動生成>` | 学習用に`owner`と`costCenter`を付けていない例。Blobやファイルは置かない |
| リソースロック | `lock-storage-delete` | `stok<自動生成>`に付ける削除ロック |
| リソースロック | `lock-rg-delete` | 手順6で自分でリソースグループに付ける削除ロック。子リソースに継承されることを確かめる |

## 前提条件

- Azureサブスクリプション(従量課金または無料枠)
- サブスクリプションで、リソースグループの作成、タグ、ロック、カスタムポリシー定義、ポリシー割り当てを行える権限。`所有者`が最も簡単。個別のロールなら`共同作成者`と`ユーザーアクセス管理者`の組み合わせ、または同等のカスタムロールが必要。`共同作成者`だけではロックとポリシー割り当てを作れない
- Bash、Azure CLI、Git。手元のPCかAzure Cloud Shellで使う。Cloud ShellにはAzure CLIとGitが入っている
- 約60〜90分の時間。ポリシー評価の反映待ちが長いときは、さらにかかることがある

### 課金の目安

料金はリージョン、為替、操作回数、無料枠の適用で変わります。始める前に公式の料金ページで確かめ、次の考え方を目安にしてください。

| リソース | 課金の単位 | この演習での目安 |
|---|---|---|
| Azure Policy | Azureリソースに対するポリシー評価は追加料金なし | 0円。ゲスト構成ポリシーなど別の機能は使わない。[Azure Policyの料金](https://azure.microsoft.com/pricing/details/azure-policy/) |
| リソースロック | なし | 0円 |
| ストレージアカウント2個(Standard_LRS、StorageV2) | 保存量と操作回数 | データを置かなければ保存料金はほぼ0円。デプロイとタグ操作の課金はごく少額で、数時間の演習なら通常は数円以内に収まる見込み。[Blob Storageの料金](https://azure.microsoft.com/pricing/details/storage/blobs/) |
| リソースグループ | なし | 0円。中のリソースの課金だけが発生する |

「ほぼ0円」でも0円とは限りません。終わったら必ず[削除](#削除)の手順で片付け、翌日以降にコスト管理画面でも請求対象が残っていないかを確かめてください。

## 構築手順

以降のコマンドは、同じBashのセッションで実行します。セッションが切れたら、手順2の変数と手順4の出力変数を設定し直してください。

### 1. クローンしてサインインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az900/policy-governance-bicep
az login
az account set --subscription "<使うサブスクリプションの名前>"
az account show --query name -o tsv
```

Cloud Shellでは`az login`は不要です。

**期待結果**: 最後のコマンドで、使うサブスクリプションの名前が表示される。

### 2. 変数を決めてプロバイダーを登録する

貼り付ける前に、`OWNER`の`student01`を自分の受講者番号やチーム名に書き換えてください。

```bash
PREFIX=az900gov
RG="rg-${PREFIX}"
LOCATION=japaneast
OWNER=student01
```

`owner`タグは、メールアドレスや個人を特定できる値ではなく、受講者番号やチーム名にしてください。次にリソースプロバイダーを登録します。登録済みなら、何も変わりません。`Microsoft.Authorization`は既定で登録されているため、ここではポリシーのコンプライアンス状態を読む`Microsoft.PolicyInsights`と、ストレージを作る`Microsoft.Storage`を登録します。

```bash
for p in Microsoft.PolicyInsights Microsoft.Storage; do
  az provider register --namespace "$p" --wait
done
```

**期待結果**: プロバイダーの登録がエラーなく終わる。

### 3. デプロイする

まず`what-if`で、何が作られるかを確かめます。

```bash
az deployment sub what-if \
  --name az900-policy-governance \
  --location "$LOCATION" \
  --template-file main.bicep \
  --parameters prefix="$PREFIX" location="$LOCATION" owner="$OWNER"
```

問題がなければデプロイします。

```bash
az deployment sub create \
  --name az900-policy-governance \
  --location "$LOCATION" \
  --template-file main.bicep \
  --parameters prefix="$PREFIX" location="$LOCATION" owner="$OWNER" \
  --query properties.provisioningState -o tsv
```

変えられるパラメーターは次のとおりです。

| パラメーター | 既定値 | 内容 |
|---|---|---|
| `prefix` | `az900gov` | リソースグループ名`rg-<prefix>`を決める短い接頭辞。3〜8文字 |
| `location` | デプロイ先の場所 | リソースを作るAzureリージョン |
| `owner` | `az900-learner` | `owner`タグに入れる値 |

**期待結果**: `Succeeded`と表示される。失敗したときは[トラブルシュート](#トラブルシュート)を見る。

### 4. 作られた名前を変数に入れる

ストレージアカウント名は自動生成です。次の関数でデプロイ出力を読み、後の手順で使います。

```bash
out() { az deployment sub show -n az900-policy-governance --query "properties.outputs.$1.value" -o tsv; }
RG=$(out resourceGroupName)
GOOD_SA=$(out compliantStorageAccountName)
BAD_SA=$(out nonCompliantStorageAccountName)
ASSIGNMENT=$(out policyAssignmentName)
SCOPE=$(out policyAssignmentScope)
printf 'RG=%s\nGOOD_SA=%s\nBAD_SA=%s\nASSIGNMENT=%s\n' "$RG" "$GOOD_SA" "$BAD_SA" "$ASSIGNMENT"
```

**期待結果**: 4つの変数に値が入る。`GOOD_SA`は`stok`、`BAD_SA`は`stbad`で始まる。

## 演習手順

### 5. タグの違いを見る

リソースグループと2つのストレージアカウントのタグを比べます。

```bash
az group show -n "$RG" --query tags -o jsonc
az storage account show -g "$RG" -n "$GOOD_SA" --query tags -o jsonc
az storage account show -g "$RG" -n "$BAD_SA" --query tags -o jsonc
```

**期待結果**:

- `stok<自動生成>`には`environment`、`owner`、`costCenter`がある
- `stbad<自動生成>`には`owner`と`costCenter`が無い

タグはリソースの動作を変えるものではなく、人や自動化のための分類情報です。今回は、`owner`が管理責任、`costCenter`が費用の負担先を表すというルールを想定します。

### 6. リソースロックを確かめる

最初は、準拠のストレージアカウントに付いたロックだけがあります。一覧を見ます。

```bash
az lock list \
  --resource-group "$RG" \
  --resource "$GOOD_SA" \
  --resource-type Microsoft.Storage/storageAccounts \
  -o table
```

ストレージアカウントに付いたロックの詳細を確かめます。

```bash
az lock show \
  --name lock-storage-delete \
  --resource-group "$RG" \
  --resource "$GOOD_SA" \
  --resource-type Microsoft.Storage/storageAccounts \
  --query '{name:name,level:level,notes:notes}' -o jsonc
```

次のコマンドは、ロックで失敗させるための確認用です。実際に消えるわけではありませんが、ロックが無い状態で実行するとストレージアカウントが消えるため、必ず直前の`az lock show`でロックがあることを確かめてから実行してください。

```bash
az storage account delete -g "$RG" -n "$GOOD_SA" --yes
```

**期待結果**: `CanNotDelete`や`ScopeLocked`を含むエラーになり、削除できない。エラーメッセージで、ストレージアカウントに付けたロックが削除操作を止めたことを読み取る。

次に、リソースグループにも削除ロックを付けます。

```bash
az lock create \
  --name lock-rg-delete \
  --resource-group "$RG" \
  --lock-type CanNotDelete \
  --notes "AZ-900 hands-on resource group lock"

az lock show \
  --name lock-rg-delete \
  --resource-group "$RG" \
  --query '{name:name,level:level,notes:notes}' -o jsonc
```

親のスコープに付けたロックは子リソースに継承されます。`lock-storage-delete`を直接付けていない`stbad<自動生成>`も、リソースグループのロックで削除できなくなります。直前の`az lock show`でロックがあることを確かめてから、試します。

```bash
az storage account delete -g "$RG" -n "$BAD_SA" --yes
```

**期待結果**: このストレージアカウントにも直接のロックが無いのに、`CanNotDelete`や`ScopeLocked`を含むエラーになる。親のリソースグループのロックが継承されていることが分かる。

削除ロックは変更を止めません。たとえばタグの追加はできます。変更も止めたい重要なリソースには、用途を限定して`ReadOnly`ロックを使います。

### 7. ポリシーの割り当てと定義を見る

Azure CLIで割り当てを確かめます。

```bash
az policy assignment show \
  --name "$ASSIGNMENT" \
  --scope "$SCOPE" \
  --query '{name:name,scope:scope,policyDefinitionId:policyDefinitionId,enforcementMode:enforcementMode}' \
  -o jsonc
```

ポリシー定義のルールを確かめます。

```bash
az policy definition show \
  --name az900-required-tags-audit \
  --query '{displayName:displayName,mode:mode,rule:policyRule}' \
  -o jsonc
```

**期待結果**: `anyOf`の中に`environment`、`owner`、`costCenter`を調べる条件があり、`effect`が`audit`である。

ポータルでも見ます。

1. [Azure portal](https://portal.azure.com/)を開く
2. 検索バーで`ポリシー`を開く
3. 左メニューの[コンプライアンス]を開く
4. `AZ-900 hands-on: required tags audit`を探し、割り当てを開く

### 8. コンプライアンス状態を可視化する

ポリシー評価はすぐに表示されないことがあります。リソースグループのスキャンを開始し、終わるまで待ちます。

```bash
az policy state trigger-scan -g "$RG"
```

評価結果を表示します。`resourceId`にはサブスクリプションIDを含む完全なIDが出るため、共有画面に貼るときは注意してください。

```bash
az policy state list -g "$RG" -a "$ASSIGNMENT" \
  --query "[].{resource:resourceId,state:complianceState,policy:policyAssignmentName}" \
  -o table
```

**期待結果**:

| ストレージアカウント | 期待する状態 | 理由 |
|---|---|---|
| `stok<自動生成>` | `Compliant` | 必須タグがすべてある |
| `stbad<自動生成>` | `NonCompliant` | `owner`と`costCenter`が無い |

このポリシー定義のモードは`Indexed`なので、リソースグループ自体は評価対象外です。リソースグループも評価するポリシーでは、モードを`All`にします。

ポータルの[ポリシー]>[コンプライアンス]でも、割り当てを開いて非準拠リソースを確かめます。ポータルの方が、非準拠の理由と対象リソースを視覚的に追いやすいことを確かめてください。

### 9. 非準拠リソースを修復する

`stbad<自動生成>`に不足しているタグを追加します。`--is-incremental`を付けると、既存の`course`や`environment`を消さずに追加できます。

```bash
BAD_ID=$(az storage account show -g "$RG" -n "$BAD_SA" --query id -o tsv)
az resource tag --ids "$BAD_ID" --is-incremental \
  --tags owner="$OWNER" costCenter=az900-governance
az storage account show -g "$RG" -n "$BAD_SA" --query tags -o jsonc
```

タグが付いたことを確かめたら、もう一度評価します。

```bash
az policy state trigger-scan -g "$RG"
az policy state list -g "$RG" -a "$ASSIGNMENT" \
  --query "[].{resource:resourceId,state:complianceState,policy:policyAssignmentName}" \
  -o table
```

**期待結果**: 2つのストレージアカウントが`Compliant`になる。

### 10. AuditとDenyの違いを整理する

このテンプレートの効果は`Audit`です。`stbad<自動生成>`は必須タグが無い状態でも作成でき、後からコンプライアンス画面で非準拠として見えました。これが監査の動作です。

効果が`Deny`なら、条件に合わないリソースの作成や更新自体が拒否されます。たとえば必須タグの無いストレージアカウントを作ろうとすると、デプロイがエラーになります。組織では、まず`Audit`で現状を把握し、例外や移行期間を決めてから`Deny`や`Modify`を使うことがあります。

| 効果 | 動作 | AZ-900でのポイント |
|---|---|---|
| `Audit` | 違反を記録するが、作成や更新は止めない | 現状把握に向く |
| `Deny` | 条件に合わない作成や更新を拒否する | ルールを強制できる |
| `Modify` | タグなどを自動的に追加・変更する | 修正を自動化できる |

## 理解度確認問題

### 問1

`owner`タグが無いリソースを作れないようにしたいです。最も適切な効果はどれですか。

- A. `Audit`
- B. `Deny`
- C. `Manual`
- D. `Disabled`

<details>
<summary>解答</summary>

**正解: B**

- B: `Deny`は条件に合わない作成や更新を拒否する。
- A(誤り): `Audit`は非準拠を記録するが、作成は止めない。
- C(誤り): `Manual`は手動で状態を記録するための効果で、作成を自動で止めない。
- D(誤り): `Disabled`は評価しない。

</details>

### 問2

削除ロックを付けたストレージアカウントに、タグを追加できますか。

- A. できる。削除ロックは削除を止めるが、通常の変更は止めない
- B. できない。削除ロックでは読み取り以外の操作がすべて失敗する
- C. できる。ただし必ずリソースグループも同時に変更される
- D. できない。タグだけがロックの対象外だから

<details>
<summary>解答</summary>

**正解: A**

- A: `CanNotDelete`は削除を止めるが、読み取りや変更は止めない。
- B(誤り): 読み取り以外の変更も止めるのは`ReadOnly`ロック。
- C(誤り): リソースのタグを変えても、リソースグループのタグは自動では変わらない。
- D(誤り): タグはロックの対象外ではなく、削除ロックでは変更できる。

</details>

### 問3

タグを追加したのにコンプライアンス状態がすぐに変わりません。最初に行うこととして適切なものはどれですか。

- A. サブスクリプションを削除する
- B. ポリシー評価スキャンを開始し、反映されるまで待つ
- C. ストレージアカウントを課金の高いSKUに変える
- D. リソースロックを読み取り専用に変える

<details>
<summary>解答</summary>

**正解: B**

- B: ポリシー評価は非同期で、反映に時間がかかる。`az policy state trigger-scan`でスキャンを開始できる。
- A(誤り): 破壊的で、コンプライアンス確認とは関係ない。
- C(誤り): SKUはポリシーのタグ評価に関係ない。
- D(誤り): ロックの種類はポリシー評価の遅延と関係ない。

</details>

### 問4

この演習の後片付けで、リソースグループを削除する前に必要なものはどれですか。

- A. ロックを削除する
- B. すべてのタグを削除する
- C. ストレージアカウントを従量課金に変える
- D. Azure Policyを無料版に変える

<details>
<summary>解答</summary>

**正解: A**

- A: リソースグループとストレージアカウントの削除ロックを外さないと削除できない。
- B(誤り): タグは削除を妨げない。
- C(誤り): ストレージアカウントのSKU変更は不要で、課金の支払い方法を変える操作でもない。
- D(誤り): Azure PolicyのAzureリソース向け評価に無料版・有料版の切り替えはない。

</details>

## 削除

ロックが付いたままでは削除できません。また、カスタムポリシー定義はリソースグループではなくサブスクリプションに作られるため、リソースグループを消すだけでは残ります。ロック解除、ポリシー割り当ての削除、リソースグループの削除、ポリシー定義の削除、デプロイ履歴の削除の順に進めてください。

次の変数はデプロイ出力を使わず、固定の名前だけから作ります。そのため、デプロイが途中で失敗して出力が無い場合でも同じ手順で片付けられます。`PREFIX`を手順2から変えていた場合は、1行目を同じ値に書き換えてください。

```bash
PREFIX=az900gov
DEPLOYMENT=az900-policy-governance
RG="rg-${PREFIX}"
ASSIGNMENT=az900tag-audit
DEFINITION=az900-required-tags-audit
printf 'RG=%s\nASSIGNMENT=%s\nDEFINITION=%s\n' "$RG" "$ASSIGNMENT" "$DEFINITION"
```

### 削除1. ロックを解除する

デプロイが完了していないと、ストレージアカウント名はデプロイ出力から読めません。そこで、最初にリソースグループの`lock-rg-delete`を外し、その後でリソースグループ内のストレージアカウントを一覧して、見つかった各アカウントから`lock-storage-delete`を消します。リソースグループが無い場合は何もしません。

```bash
if [ "$(az group exists --name "$RG")" = "true" ]; then
  if az lock show --name lock-rg-delete --resource-group "$RG" >/dev/null 2>&1; then
    az lock delete --name lock-rg-delete --resource-group "$RG"
  fi

  for sa in $(az storage account list -g "$RG" --query "[].name" -o tsv); do
    if az lock show \
      --name lock-storage-delete \
      --resource-group "$RG" \
      --resource "$sa" \
      --resource-type Microsoft.Storage/storageAccounts >/dev/null 2>&1; then
      az lock delete \
        --name lock-storage-delete \
        --resource-group "$RG" \
        --resource "$sa" \
        --resource-type Microsoft.Storage/storageAccounts
    fi
  done
fi
```

残っているロックを確かめます。リソースグループのロックと、各ストレージアカウントのロックは別のスコープに付くため、両方を見ます。

```bash
if [ "$(az group exists --name "$RG")" = "true" ]; then
  echo "リソースグループのロック:"
  az lock list -g "$RG" -o table

  echo "ストレージアカウントのロック:"
  for sa in $(az storage account list -g "$RG" --query "[].name" -o tsv); do
    echo "$sa"
    az lock list \
      --resource-group "$RG" \
      --resource "$sa" \
      --resource-type Microsoft.Storage/storageAccounts \
      -o table
  done
fi
```

**期待結果**: `lock-storage-delete`と`lock-rg-delete`が表示されない。演習中に自分で追加したロックが表示された場合は、そのロックも削除する。

### 削除2. ポリシー割り当てを削除する

ポリシー割り当てはリソースグループをスコープに作られるため、リソースグループのロックを外してから消します。カスタムポリシー定義を後で削除できるように、割り当てを消します。割り当て名はテンプレートで固定されているため、デプロイ出力が無くても指定できます。

```bash
if [ "$(az group exists --name "$RG")" = "true" ]; then
  if az policy assignment show --name "$ASSIGNMENT" --resource-group "$RG" >/dev/null 2>&1; then
    az policy assignment delete --name "$ASSIGNMENT" --resource-group "$RG"
  fi
fi
```

**期待結果**: エラーなく終わる。割り当てやリソースグループが既に無い場合は何も実行されない。

### 削除3. リソースグループを削除する

リソースグループを消すと、中にある2つのストレージアカウントも消えます。デプロイが途中で失敗し、片方しか無い場合も、そのストレージアカウントを含めて消えます。

```bash
if [ "$(az group exists --name "$RG")" = "true" ]; then
  az group delete --name "$RG" --yes
fi
az group exists --name "$RG"
```

**期待結果**: `false`と表示される。

### 削除4. カスタムポリシー定義を削除する

サブスクリプションに残った定義を消します。定義が既に無い場合は何もしません。

```bash
if az policy definition show --name "$DEFINITION" >/dev/null 2>&1; then
  az policy definition delete --name "$DEFINITION"
fi
```

### 削除5. デプロイ履歴を削除する

デプロイ履歴を消してもリソースは消えませんが、同じデプロイ名を別の場所で使い直しやすくなります。ここまでの手順でリソースを消してから、履歴を消します。

```bash
if az deployment sub show --name "$DEPLOYMENT" >/dev/null 2>&1; then
  az deployment sub delete --name "$DEPLOYMENT"
fi
```

### 削除6. 残っているものがないかを確かめる

```bash
az group exists --name "$RG"

if [ "$(az group exists --name "$RG")" = "true" ]; then
  az policy assignment list \
    --resource-group "$RG" \
    --query "[?name=='az900tag-audit'].{name:name,scope:scope}" -o table
fi

az policy definition list \
  --query "[?name=='az900-required-tags-audit'].name" -o tsv

az deployment sub list \
  --query "[?name=='az900-policy-governance'].name" -o tsv
```

**期待結果**:

- 1つ目は`false`
- ポリシー割り当て、ポリシー定義、デプロイ履歴は何も表示されない

最後に、ポータルの[コスト管理と請求]で、この演習のリソースが残っていないかを確かめてください。

## トラブルシュート

### 1. デプロイが`AuthorizationFailed`で失敗する

ポリシー定義、ポリシー割り当て、ロックは`Microsoft.Authorization`の操作です。`共同作成者`だけでは足りません。サブスクリプションの`所有者`で試すか、`ユーザーアクセス管理者`、または必要な`Microsoft.Authorization`操作を持つカスタムロールを追加してください。

### 2. `what-if`で`location`が空になる、または場所の指定を求められる

`az deployment sub`コマンドの`--location`と、テンプレートの`location`パラメーターの両方を指定しているかを確かめます。このREADMEでは、両方に同じ`$LOCATION`を使います。

### 3. コンプライアンスの行が出ない、または古いままになる

評価は非同期です。次を確かめます。

```bash
az policy state trigger-scan -g "$RG"
az policy state list -g "$RG" -a "$ASSIGNMENT" -o table
```

それでも出ないときは10〜30分待ってからもう一度確かめます。`ASSIGNMENT`が空なら、手順4の出力変数を設定し直してください。

### 4. すべて`Compliant`になり、非準拠の例が見つからない

手順9の修復を済ませた後なら正常です。修復前なら、`stbad<自動生成>`のタグを確かめます。

```bash
az storage account show -g "$RG" -n "$BAD_SA" --query tags -o jsonc
```

`owner`と`costCenter`が既にある場合は、手順9を済ませたものとして演習を進められます。スペルや大文字小文字を変えてタグを付けた場合は、Azure Portalのタグ画面で実際のキーを確かめてください。

### 5. `az storage account delete`で削除できてしまった

ロックが作成されていないか、別のストレージアカウントを指定した可能性があります。削除できた時点でロックの確認にはなっていないため、`main.bicep`を再デプロイしてストレージアカウントとロックを作り直してください。データは置いていないため、ストレージアカウント自体は再デプロイで作り直せます。

### 6. リソースグループの削除が`ScopeLocked`で失敗する

リソースグループのロックと、各ストレージアカウントのロックは別のスコープに付きます。削除1の「残っているロックを確かめます」のコマンドで両方を確かめ、もう一度削除1を実行して`lock-storage-delete`と`lock-rg-delete`を外します。その後、もう一度削除3を行います。演習中に自分で追加したロックがあれば、それも削除してください。

### 7. ポリシー定義の削除が失敗する

割り当てが残っていると、定義は削除できません。次で残っている割り当てを探します。オプションを付けないと、サブスクリプションに直接付いた割り当てだけが表示されます。この演習の割り当てはリソースグループに付くため、`--disable-scope-strict-match`を付けて配下のスコープも含めます。

```bash
az policy assignment list \
  --disable-scope-strict-match \
  --query "[?contains(policyDefinitionId, 'az900-required-tags-audit')].{name:name,scope:scope}" -o table
```

表示された割り当てについて、対象のスコープを壊さないことを確かめてから削除します。この演習で作った割り当ては`az900tag-audit`だけです。

### 8. ストレージアカウント名が競合してデプロイに失敗する

名前は`uniqueString()`で生成しますが、全世界で一意である必要があるため、ごくまれに競合する可能性があります。`PREFIX`を`az900g2`などに変えて手順2からやり直してください。前回作ったリソースが残っているときは、先に[削除](#削除)を行います。削除手順はデプロイ出力を使わないため、前回のデプロイが途中で失敗していても片付けられます。

## 参考

- [Azure Policyの概要](https://learn.microsoft.com/azure/governance/policy/overview)
- [Azure Policyの効果](https://learn.microsoft.com/azure/governance/policy/concepts/effects)
- [リソースのロック](https://learn.microsoft.com/azure/azure-resource-manager/management/lock-resources)
- [リソースのタグ付け](https://learn.microsoft.com/azure/azure-resource-manager/management/tag-resources)
- [Bicepのサブスクリプションデプロイ](https://learn.microsoft.com/azure/azure-resource-manager/bicep/deploy-to-subscription)
