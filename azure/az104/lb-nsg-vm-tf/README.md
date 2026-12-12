# lb-nsg-vm-tf

Standardパブリックロードバランサーの後ろにLinux VMを2台置き、負荷分散・ヘルスプローブ・NSGの受信規則の動きを手を動かして確かめる構成を、Terraformで作るハンズオンです。VMにはパブリックIPを付けず、受信で開けるのはNSGの`Allow-HTTP`(TCP 80)だけにします。SSH(22)は開けません。各VMはUbuntuに最初から入っている`python3 -m http.server 80`で、自分のホスト名とプライベートIPを返すページを配信します。

教材・検証用の構成です。HTTPS化・監視・バックアップ・可用性ゾーンなどを省いているため、本番環境には使わないでください。

## 構成

![構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| リソースグループ(`azurerm_resource_group`) | すべてのリソースの入れ物。`rg-<prefix>-lb-nsg-vm` |
| 仮想ネットワーク・サブネット(`azurerm_virtual_network`・`azurerm_subnet`) | `vnet-<prefix>`(10.0.0.0/16)の中に`snet-web`(10.0.1.0/24)を作る。`default_outbound_access_enabled = false`で、VMから外へ出る既定の送信アクセスを使わない |
| NSG(`azurerm_network_security_group`) | `nsg-<prefix>-web`をサブネットに関連付ける。受信規則は`Allow-HTTP`(優先度200、TCP 80、送信元`Internet`)の1本だけで、SSH(22)を許可する規則は作らない。ヘルスプローブは既定の規則`AllowAzureLoadBalancerInBound`(送信元`AzureLoadBalancer`)で通る |
| パブリックIP(`azurerm_public_ip`) | ロードバランサーのフロントエンドに付ける静的なStandard SKUのIP。`pip-<prefix>-lb` |
| ロードバランサー(`azurerm_lb`ほか) | Standard SKUの`lb-<prefix>`。フロントエンド`fe-public`、バックエンドプール`be-web`、HTTP 80のパス`/`を5秒間隔で見るヘルスプローブ`probe-http`、TCP 80→80の負荷分散ルール`rule-http`を持つ |
| VM(`azurerm_linux_virtual_machine`) | `vm-1`と`vm-2`。Ubuntu 24.04、既定のサイズは`Standard_B1ls`。パブリックIPなし、パスワード認証は無効。`custom_data`(cloud-init)で、ホスト名とプライベートIPを書いたHTMLを`python3 -m http.server 80`で配信するsystemdサービス`lab-web`を起動する。パッケージを取りに行かないため、NAT Gatewayなどの送信経路がなくても起動する |
| SSH鍵(`tls_private_key`) | Azureの仕様上、パスワード認証を無効にしたLinux VMには公開鍵が必要なので、Terraformで生成して登録する。ログインには使わない(SSHのポートを開けていない) |

## 前提

- Azureサブスクリプション(従量課金)
- サインインするユーザーに、リソースグループを作れる`共同作成者`以上の権限があること
- **Azure Cloud Shell**(ブラウザのみで実行でき、TerraformとAzure CLIが最初から入っている)または手元のPCに以下が入っていること
  - Terraform 1.6以上
  - Azure CLI
  - Git
  - curl

### 課金の目安

作成している間、次の料金がかかる。2026年12月時点の東日本リージョンの従量課金の小売価格(USD)で、合計は1時間あたり約0.05ドル、1日つけたままにすると約1.2ドルになる。

| リソース | 単価 | 数 |
|---|---|---|
| VM `Standard_B1ls`(Linux) | 0.0068ドル/時間 | 2台 |
| Standard Load Balancer(ルール5本まで) | 0.025ドル/時間 | 1 |
| Standard 静的パブリックIP | 0.005ドル/時間 | 1 |
| OSディスク Standard HDD S4(30 GiB) | 1.536ドル/月 | 2本 |

VMを停止(割り当て解除)している間もロードバランサー・パブリックIP・ディスクの料金はかかる。終わったら[削除](#削除)まで行う。

## 手順

以降のコマンドは、Azure Cloud Shell(Bash)または手元のターミナルで実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/lb-nsg-vm-tf
```

### 2. Azureにログインする

手元のPCで実行するときだけ、`az login`でサインインする(Azure Cloud Shellではすでにログイン済みのため不要)。

```bash
az login
az account set --subscription "<使うサブスクリプションのIDまたは名前>"
```

### 3. デプロイする

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

`Enter a value:`と聞かれたら`yes`を入力する。2〜3分で完了し、出力に`lb_url`、`resource_group_name`、`nsg_name`、`vm_names`が表示される。

`Standard_B1ls`の作成がクォータやSKUの制限で失敗するときは、`az vm list-skus -l japaneast --size Standard_B -o table`で使えるサイズを探し、`terraform.tfvars`の`vm_size`を`Standard_B1s`などに変えてもう一度`terraform apply`を実行する。

以降の手順で使う値を変数に入れておく。

```bash
LB_URL=$(terraform output -raw lb_url)
RG=$(terraform output -raw resource_group_name)
NSG=$(terraform output -raw nsg_name)
```

### 4. 2台に負荷分散されることを確かめる

`terraform apply`が終わってからVMの中でWebサーバーが起動するまで、1〜3分かかる。次のコマンドで12回アクセスし、応答したVMの名前を数える。

```bash
for i in $(seq 1 12); do curl -s -m 3 "$LB_URL" | grep -o '<h1>[^<]*</h1>'; done | sort | uniq -c
```

`vm-1`と`vm-2`の両方が数えられれば負荷分散されている。片方しか出ないときは、もう片方のWebサーバーがまだ起動していない。1分ほど待って再実行する。

```text
      7 <h1>vm-1</h1>
      5 <h1>vm-2</h1>
```

ロードバランサーは送信元IP・送信元ポート・宛先IP・宛先ポート・プロトコルの5つの値のハッシュで振り分け先を決める。`curl`は毎回違う送信元ポートを使うので、同じPCからでも2台に分かれる。ブラウザでは接続を使い回すため、再読み込みしても同じVMが表示されることが多い。

### 5. NSGの拒否規則で遮断し、削除して戻す

`Allow-HTTP`(優先度200)より優先度の数字が小さい拒否規則を追加する。NSGは優先度の数字が小さい規則から評価し、最初に一致した規則で許可か拒否かを決める。

```bash
az network nsg rule create -g "$RG" --nsg-name "$NSG" -n Deny-HTTP \
  --priority 100 --direction Inbound --access Deny --protocol Tcp \
  --source-address-prefixes Internet --source-port-ranges '*' \
  --destination-address-prefixes '*' --destination-port-ranges 80
```

30秒ほど待ってからアクセスすると、応答がなくなり`000`(タイムアウト)が表示される。

```bash
for i in 1 2 3 4; do curl -s -m 5 -o /dev/null -w '%{http_code}\n' "$LB_URL"; done
```

拒否規則の送信元を`Internet`にしているので、送信元`AzureLoadBalancer`のヘルスプローブは既定の規則で通り続ける。遮断しているのはNSGで、ロードバランサーは2台とも正常と判断したままになっている。送信元を`*`にするとヘルスプローブも拒否され、2台とも切り離される。

規則を削除し、30秒ほど待ってから手順4のコマンドを実行すると、`vm-1`と`vm-2`の応答が戻る。

```bash
az network nsg rule delete -g "$RG" --nsg-name "$NSG" -n Deny-HTTP
```

### 6. VMを1台止めても応答が続くことを確かめる

`vm-2`を停止(割り当て解除)する。

```bash
az vm deallocate -g "$RG" -n vm-2
```

コマンドが終わったら手順4のコマンドを実行する。ヘルスプローブが`vm-2`の応答がないことを検知してバックエンドプールの振り分け先から外すため、すべての応答が`vm-1`になり、タイムアウトは出ない。

```text
     12 <h1>vm-1</h1>
```

AzureポータルでロードバランサーのMetrics(メトリック)を開き、`Health Probe Status`(正常性プローブの状態)をバックエンドIPアドレスで分割すると、`vm-2`のIPが0%に下がっていることも見られる。

`vm-2`を起動し、1〜2分待ってから手順4のコマンドを実行すると、`vm-2`の応答が戻る。

```bash
az vm start -g "$RG" -n vm-2
```

## うまくいかないとき

- いつまでも片方のVMしか応答しないときは、応答していない側のVMのWebサーバーが起動していない。SSHを開けていないので、Azureポータルで応答していないVMの[ヘルプ] > [ブート診断] > [シリアルログ]を開き、cloud-initのエラーと`lab-web.service`の起動を確かめる。
- 2台とも応答しないときは、NSGに手順5の`Deny-HTTP`が残っていないかを`az network nsg rule list -g "$RG" --nsg-name "$NSG" -o table`で確かめる。

## 削除

使い終わったら削除する。VMを停止していても、ロードバランサー・パブリックIP・ディスクの料金はかかり続ける。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。数分で終わる。終わったら、リソースグループが残っていないことを確かめる。`false`と表示されれば、このハンズオンで作ったリソースはすべて削除されている。

```bash
az group exists -n rg-lab-az104-lb-nsg-vm
```

`prefix`を変えた場合は、`rg-<prefix>-lb-nsg-vm`に読み替える。

手順5の`Deny-HTTP`を削除し忘れていても、NSGごと削除されるので`terraform destroy`は失敗しない。

仮想ネットワークを初めて作ったサブスクリプションでは、Azureが`NetworkWatcherRG`リソースグループと`NetworkWatcher_japaneast`を自動で作ることがある。Network Watcher自体に料金はかからず、Terraformの管理外なので`terraform destroy`では消えない。
