// Blob Storage のデータ保護、ライフサイクル管理、ユーザー委任 SAS を試すハンズオン。
// リソースグループを先に作り、その中へデプロイする。

targetScope = 'resourceGroup'

@description('リージョン。既定はリソースグループと同じ')
param location string = resourceGroup().location

@description('Blob を操作する受講者の Microsoft Entra ID のオブジェクト ID')
param learnerObjectId string

@description('learnerObjectId の種類。サービスプリンシパルで実行するときだけ変える')
@allowed([
  'User'
  'ServicePrincipal'
])
param learnerPrincipalType string = 'User'

@description('論理削除した Blob とコンテナーを復元できる日数')
@minValue(1)
@maxValue(365)
param softDeleteRetentionDays int = 7

// 名前は全世界で一意にする。同じサブスクリプションとリソースグループなら毎回同じ値になる
var storageAccountName = 'stblob${uniqueString(resourceGroup().id)}'

var documentsName = 'documents'
var projectName = 'project-2026'

var tags = {
  lab: 'az104-blob-data-protection'
}

// 組み込みロール Storage Blob Data Owner。ID は全テナント共通の公開値。
// 過去のバージョンの削除 (deleteBlobVersion) が Storage Blob Data Contributor に含まれないため、Owner を使う
var blobDataOwnerRoleId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS'
  }
  properties: {
    accessTier: 'Hot'
    // HTTPS を必須にし、TLS 1.2 より古い接続を拒否する
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
    // コンテナーの設定にかかわらず、匿名アクセスを禁止する
    allowBlobPublicAccess: false
    // アカウントキーと、キーで署名した SAS を使えなくする。ユーザー委任 SAS は使える
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
  }

  resource blobService 'blobServices' = {
    name: 'default'
    properties: {
      // 上書きと削除の前の内容を、過去のバージョンとして残す
      isVersioningEnabled: true
      // 削除した過去のバージョンを、保持期間の間だけ復元できるようにする
      deleteRetentionPolicy: {
        enabled: true
        days: softDeleteRetentionDays
        allowPermanentDelete: false
      }
      // コンテナーごと削除したときに備える。Blob の論理削除とは別の設定
      containerDeleteRetentionPolicy: {
        enabled: true
        days: softDeleteRetentionDays
      }
    }

    resource documents 'containers' = {
      name: documentsName
      properties: {
        publicAccess: 'None'
      }
    }

    resource project 'containers' = {
      name: projectName
      properties: {
        publicAccess: 'None'
      }
    }
  }

  // ルールはすぐには実行されない。設定してから最初の実行が始まるまで、最大 24 時間かかる
  resource lifecycle 'managementPolicies' = {
    name: 'default'
    properties: {
      policy: {
        rules: [
          {
            name: 'tier-reports'
            enabled: true
            type: 'Lifecycle'
            definition: {
              filters: {
                blobTypes: [
                  'blockBlob'
                ]
                // コンテナー名から書く
                prefixMatch: [
                  '${documentsName}/reports/'
                ]
              }
              actions: {
                baseBlob: {
                  tierToCool: {
                    daysAfterModificationGreaterThan: 30
                  }
                  tierToCold: {
                    daysAfterModificationGreaterThan: 90
                  }
                  tierToArchive: {
                    daysAfterModificationGreaterThan: 180
                  }
                  delete: {
                    daysAfterModificationGreaterThan: 2555
                  }
                }
              }
            }
          }
          {
            // 過去のバージョンは自動では消えず、容量の料金がかかり続ける
            name: 'delete-old-versions'
            enabled: true
            type: 'Lifecycle'
            definition: {
              filters: {
                blobTypes: [
                  'blockBlob'
                ]
                prefixMatch: [
                  '${documentsName}/'
                ]
              }
              actions: {
                version: {
                  delete: {
                    daysAfterCreationGreaterThan: 90
                  }
                }
              }
            }
          }
        ]
      }
    }
    dependsOn: [
      blobService
    ]
  }
}

// 受講者に、この Storage Account の中だけで Blob の全操作とユーザー委任キーの取得を許可する
resource learnerRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, learnerObjectId, blobDataOwnerRoleId)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', blobDataOwnerRoleId)
    principalId: learnerObjectId
    principalType: learnerPrincipalType
  }
}

output storageAccountName string = storage.name
output documentsContainerName string = documentsName
output projectContainerName string = projectName
