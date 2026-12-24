// Storage Account (Blob) に、VNet の中から Private Endpoint 経由で接続するハンズオン。
// リソースグループを先に作り、その中へデプロイする。

targetScope = 'resourceGroup'

@description('リソース名に付ける接頭辞')
@minLength(2)
@maxLength(20)
param prefix string = 'lab-az104'

@description('リージョン。既定はリソースグループと同じ')
param location string = resourceGroup().location

@description('検証用 VM のサイズ')
param vmSize string = 'Standard_B2ats_v2'

@description('検証用 VM の管理者ユーザー名')
param adminUsername string = 'azureuser'

@description('検証用 VM に登録する SSH 公開鍵。ログインには使わないが、パスワード認証を無効にすると必須')
param sshPublicKey string

// 名前は全世界で一意にする。同じサブスクリプションとリソースグループなら毎回同じ値になる
var storageAccountName = 'stlab${uniqueString(resourceGroup().id)}'

// Blob の Private Endpoint で使うゾーン名は固定 (privatelink.blob.core.windows.net)。変えると名前解決できない
var privateDnsZoneName = 'privatelink.blob.${environment().suffixes.storage}'

// 組み込みロール Storage Blob Data Contributor。ID は全テナント共通の公開値
var blobDataContributorRoleId = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

// ---------------------------------------------------------------
// ネットワーク
// ---------------------------------------------------------------
// 規則は追加しない。インターネットからの受信は、既定の規則 DenyAllInBound で拒否される
resource clientNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${prefix}-client'
  location: location
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${prefix}'
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        '10.10.0.0/16'
      ]
    }
    subnets: [
      {
        name: 'snet-client'
        properties: {
          addressPrefix: '10.10.1.0/24'
          defaultOutboundAccess: false
          networkSecurityGroup: {
            id: clientNsg.id
          }
        }
      }
      {
        name: 'snet-pe'
        properties: {
          addressPrefix: '10.10.2.0/24'
          defaultOutboundAccess: false
        }
      }
    ]
  }

  resource clientSubnet 'subnets' existing = {
    name: 'snet-client'
  }

  resource endpointSubnet 'subnets' existing = {
    name: 'snet-pe'
  }
}

// ---------------------------------------------------------------
// Storage Account
// ---------------------------------------------------------------
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    accessTier: 'Hot'
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    // アカウントキーと、キーで署名した SAS を使えなくし、Microsoft Entra ID の認証だけにする
    allowSharedKeyAccess: false
    // パブリックエンドポイントを閉じる。データへの経路は Private Endpoint だけになる
    publicNetworkAccess: 'Disabled'
  }

  resource blobService 'blobServices' = {
    name: 'default'

    resource labContainer 'containers' = {
      name: 'lab'
    }
  }
}

// ---------------------------------------------------------------
// Private DNS Zone と Private Endpoint
// ---------------------------------------------------------------
resource privateDnsZone 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: privateDnsZoneName
  location: 'global'

  // ゾーンは、リンクした VNet の中からだけ参照される
  resource vnetLink 'virtualNetworkLinks' = {
    name: 'link-vnet'
    location: 'global'
    properties: {
      registrationEnabled: false
      virtualNetwork: {
        id: vnet.id
      }
    }
  }
}

resource privateEndpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-${prefix}-blob'
  location: location
  properties: {
    subnet: {
      id: vnet::endpointSubnet.id
    }
    privateLinkServiceConnections: [
      {
        name: 'blob'
        properties: {
          privateLinkServiceId: storage.id
          // Storage Account はサービスごとに Private Endpoint が要る。ここでは Blob だけをつなぐ
          groupIds: [
            'blob'
          ]
        }
      }
    ]
  }

  // A レコードの登録と削除を Azure に任せる
  resource dnsZoneGroup 'privateDnsZoneGroups' = {
    name: 'default'
    properties: {
      privateDnsZoneConfigs: [
        {
          name: 'blob'
          properties: {
            privateDnsZoneId: privateDnsZone.id
          }
        }
      ]
    }
  }
}

// ---------------------------------------------------------------
// 検証用 VM
// ---------------------------------------------------------------
// Run Command は、結果を返すために VM から Azure のパブリック IP への 443 の送信が要る。
// 受信は NSG で閉じたまま、送信の経路としてパブリック IP を付ける。
resource vmPublicIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-${prefix}-client'
  location: location
  sku: {
    name: 'Standard'
  }
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource vmNic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'nic-vm-client'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          subnet: {
            id: vnet::clientSubnet.id
          }
          publicIPAddress: {
            id: vmPublicIp.id
          }
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'vm-client'
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    hardwareProfile: {
      vmSize: vmSize
    }
    osProfile: {
      computerName: 'vm-client'
      adminUsername: adminUsername
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUsername}/.ssh/authorized_keys'
              keyData: sshPublicKey
            }
          ]
        }
      }
    }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: 'ubuntu-24_04-lts'
        sku: 'server'
        version: 'latest'
      }
      osDisk: {
        createOption: 'FromImage'
        managedDisk: {
          storageAccountType: 'Standard_LRS'
        }
      }
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: vmNic.id
        }
      ]
    }
  }
}

// VM のマネージド ID に、Blob の読み書き・削除を行う組み込みロール
// Storage Blob Data Contributor (Blob コンテナーの読み書き・削除も含む) を、
// この Storage Account スコープに限定して割り当てる
resource blobRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, vm.id, blobDataContributorRoleId)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', blobDataContributorRoleId)
    principalId: vm.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output storageAccountName string = storage.name
output privateEndpointName string = privateEndpoint.name
output privateDnsZoneName string = privateDnsZone.name
output vnetName string = vnet.name
output vmName string = vm.name
