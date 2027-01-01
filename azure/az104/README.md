# AZ-104のデモの構成図

AZ-104の授業で見せたデモのうち、構成を図にできるものの構成図をまとめました。授業の後の見返しに使ってください。図は draw.ioの元データ(.drawio)とPNGを `diagrams/` に置いています。

## 授業で見せたデモ

### Blobコンテナーと共有アクセス署名(SAS)

ストレージアカウントにプライベートのBlobコンテナーを作り、ファイルをアップロードしました。匿名ではアクセスできないことと、SAS URLでアクセスできることを、権限・開始時間と有効期限・許可するプロトコルの設定とあわせて確かめます。

![Blobコンテナーの非公開アクセスとSAS URLによるアクセスの構成図](diagrams/2_blob-sas-access.png)

### Azureファイル共有とスナップショット

ストレージアカウントにファイル共有を作り、ファイルのアップロードとディレクトリの追加をしました。スナップショットを作成し、ファイルを削除してから、スナップショットで復元できることを確かめます。

![Azureファイル共有のスナップショットの作成と復元の構成図](diagrams/2_file-snapshot.png)

### 仮想マシンへの接続(RDP・SSHとBastion)

仮想マシンを作成し、RDP(Windows)またはSSH(Linux)での接続と、Azure Bastionでの接続を比べました。RDPやSSHよりBastionが推奨される理由を確認しました。図で2つの経路を見比べられます。

![仮想マシンへの接続経路の構成図](diagrams/3_vm-connect.png)

参考: [Azure Bastionのホストを作成して接続する](https://learn.microsoft.com/azure/bastion/tutorial-create-host-portal#connect)

### 仮想マシンスケールセットのスケーリング

仮想マシンスケールセットを作成し、均一とフレキシブルのオーケストレーションモードの違いを確かめました。スケーリングのタブで、手動スケールとスケールインポリシーを見たあと、CPUしきい値(%)を使うカスタムのスケーリングポリシーに変えました。

![仮想マシンスケールセットのスケーリングの構成図](diagrams/3_vm_sclale-scaling.png)

参考: [Azureポータルでスケールセット内に仮想マシンを作成する](https://learn.microsoft.com/azure/virtual-machine-scale-sets/flexible-virtual-machine-scale-sets-portal)

### App ServiceプランとWebアプリ

LinuxのApp Serviceプランで、無料のF1サービスプランのWebアプリを作成しました。プランのスケールアップとスケールアウトの画面で、手動とルールベースの違いを見て、WebアプリのURLからプレースホルダーのページが開くことを確かめます。

![App ServiceプランとWebアプリの構成図](diagrams/3_appservice-plan-webapp.png)

参考: [App Serviceプランの管理](https://learn.microsoft.com/azure/app-service/app-service-plan-manage)、[App Serviceでアプリをスケールアップする](https://learn.microsoft.com/azure/app-service/manage-scale-up)

### Azure Container Instances

Microsoftが公開しているサンプルイメージ(aci-helloworld)から、コンテナーインスタンスを作成しました。DNS名ラベルを指定し、FQDNにアクセスして、ようこそのページが表示されることを確かめます。

![Azure Container Instancesの構成図](diagrams/3_container-aci.png)

参考: [クイックスタート: コンテナーインスタンスにDockerコンテナーをデプロイする](https://learn.microsoft.com/azure/container-instances/container-instances-quickstart-portal)

### Azure Container Apps

コンテナーアプリ環境とコンテナーアプリを作成しました。アプリケーションURLにアクセスして、ようこそのメッセージが表示されることを確かめます。

![Azure Container Appsの構成図](diagrams/3_container-apps.png)

参考: [クイックスタート: Azureポータルで最初のコンテナーアプリをデプロイする](https://learn.microsoft.com/azure/container-apps/quickstart-portal)

### パブリックロードバランサー

パブリックのロードバランサーを作成しました。フロントエンドIP構成のパブリックIPアドレスと、バックエンドプールの仮想ネットワーク、負荷分散ルール(プロトコル・ポート・ヘルスプローブ・セッション永続性)の関係を確かめます。

![パブリックロードバランサーの構成図](diagrams/4_alb-load-balancer.png)

参考: [クイックスタート: パブリックロードバランサーで仮想マシンの負荷分散を行う](https://learn.microsoft.com/azure/load-balancer/quickstart-load-balancer-standard-public-portal)

### Application Gateway

新しい仮想ネットワークとサブネットに、Application Gatewayを作成しました。バックエンドプールは空のまま作成し、作成後にターゲットを追加します。ルーティングルールを、ロードバランサーの負荷分散ルールと比べます。

![Application Gatewayの構成図](diagrams/4_alb-application-gateway.png)

参考: [クイックスタート: Application GatewayでWebトラフィックを振り分ける](https://learn.microsoft.com/azure/application-gateway/quick-create-portal)

### ネットワークセキュリティグループ(NSG)

NSGを作成し、サブネットとネットワークインターフェイスのどちらにも関連付けられることを確かめました。既定の受信・送信の規則を見たあと、サービス(例: HTTPS)と優先度を指定した新しい規則を作ります。

![NSGの関連付けの構成図](diagrams/4_nsg-association.png)

参考: [PaaSリソースへのアクセスを制限する](https://learn.microsoft.com/azure/virtual-network/tutorial-restrict-network-access-to-resources)

### Recovery Servicesコンテナーによるバックアップ

Recovery Servicesコンテナーを作成し、Azureのファイル共有と仮想マシンのバックアップを設定しました。コンテナーはファイル共有と同じリージョンに作成します。仮想マシンのDefaultPolicyは、1日1回のバックアップ、日次バックアップの30日間の保持、インスタントリカバリスナップショットの2日間の保持です。

![Recovery Servicesコンテナーによるバックアップの構成図](diagrams/5_backup-vault.png)

参考: [AzureポータルでAzureファイル共有をバックアップする](https://learn.microsoft.com/azure/backup/backup-afs)、[複数のAzure仮想マシンをバックアップする](https://learn.microsoft.com/azure/backup/tutorial-backup-vm-at-scale)

### Azure Monitorのアラートとログ分析

スコープ、条件、アクショングループ、重大度を指定して、アラートルールを作成しました。続けて、Log Analyticsのテーブルを見て、KQLのクエリを実行します。

![Azure Monitorのアラートルールとログ分析の構成図](diagrams/5_monitor-alert-log.png)

参考: [Azure Monitorでメトリックアラートを作成、表示、管理する](https://learn.microsoft.com/azure/azure-monitor/alerts/alerts-metric)

## Terraformのハンズオン

### パブリックロードバランサー・NSG・VM 2台([lb-nsg-vm-tf](lb-nsg-vm-tf/))

Standardパブリックロードバランサーの後ろにLinux VMを2台置く構成を、Terraformで作ります。`curl`で2台に負荷分散されることを確かめたあと、NSGに拒否規則を追加して遮断と復旧を見て、VMを1台止めてもヘルスプローブが切り離して応答が続くことを確かめます。手順・課金の目安・削除方法は[lb-nsg-vm-tf/README.md](lb-nsg-vm-tf/README.md)にあります。

## Bicepのハンズオン

### Blob Storageのデータ保護・ライフサイクル管理・ユーザー委任SAS([blob-data-protection-bicep](blob-data-protection-bicep/))

共有キー認証を無効にしたStorage Accountを、Bicepで作ります。誤って上書き・削除したBlobとコンテナーを、バージョニングと論理削除で戻します。続けて、ライフサイクル管理のルールを読み取り、アクセス層の違いを手動で確かめ、期限付きのユーザー委任SASで社外に共有します。確認問題も付いています。手順・課金の目安・削除方法は[blob-data-protection-bicep/README.md](blob-data-protection-bicep/README.md)にあります。

### Azure Monitorアラートの運用([monitor-alerts-lab](monitor-alerts-lab/))

Linux VMを1台、Log Analyticsワークスペース、Azure Monitor エージェント、データ収集ルール、メトリックアラート、ログアラート、アクショングループとともにBicepで作ります。SSHを開けずにRun CommandでCPU負荷とテストログを起こし、KQLでデータの到着を確かめてから、2種類のアラートの発報・メール通知・自動解決を見ます。手順・課金の目安・削除方法は[monitor-alerts-lab/README.md](monitor-alerts-lab/README.md)にあります。

### VMの監視・アラート・復元([monitor-backup-bicep](monitor-backup-bicep/))

Linux VMを1台、Log Analyticsワークスペース、データ収集ルール、アラートルール、Recovery ServicesコンテナーとともにBicepで作ります。CPUの高負荷、データの誤削除、VMの停止を順に起こし、アラートの発報を確かめてから、KQLでの調査、ファイルの回復、VMの復元を行います。理解度確認問題も付いています。手順・課金の目安・削除方法は[monitor-backup-bicep/README.md](monitor-backup-bicep/README.md)にあります。

### Private Endpointでストレージをプライベート接続する([private-endpoint-storage-bicep](private-endpoint-storage-bicep/))

パブリックアクセスを閉じたStorage Accountに、VNetの中のVMからPrivate EndpointとPrivate DNS Zoneを使って接続する構成を、Bicepで作ります。Blobを読み書きできることを確かめたあと、DNSのリンクを外して接続できなくなることと、戻すと復旧することを見ます。手順・課金の目安・削除方法は[private-endpoint-storage-bicep/README.md](private-endpoint-storage-bicep/README.md)にあります。

### VNetピアリングとNSGで2拠点ネットワークを安全に接続する([vnet-peering-nsg-bicep](vnet-peering-nsg-bicep/))

2つのVNetをピアリングでつなぎ、NSGとユーザー定義ルートで通信をHTTPだけに絞る構成を、Bicepで作ります。NSGの拒否の規則を外すとピアリング先からの通信がすべて通ることと、ルートを足すとNSGで許可していても届かなくなることを見て、Network Watcherで原因を切り分けます。手順・課金の目安・削除方法は[vnet-peering-nsg-bicep/README.md](vnet-peering-nsg-bicep/README.md)にあります。

## 自分で試した後の削除

自分のサブスクリプションで試した場合は、作成したリソースグループごと削除します。Recovery Servicesコンテナーでバックアップを有効にした場合は、先にコンテナーの[バックアップ項目]でバックアップを停止してバックアップデータを削除し、ストレージアカウントの登録を解除します。ファイル共有のバックアップはストレージアカウントに削除ロックを付けるため、ロックが残っているとリソースグループを削除できません。削除したバックアップデータは14日間論理削除の状態で残り、その間はコンテナーを削除できません。
