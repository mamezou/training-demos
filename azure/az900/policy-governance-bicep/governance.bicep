@description('リソースを作るAzureリージョン')
param location string

@description('リソース名に使う短い接頭辞')
param prefix string

@description('ownerタグに入れる値')
param owner string

@description('必須タグを監査するポリシー定義のリソースID')
param policyDefinitionId string

var nameSuffix = take(uniqueString(resourceGroup().id, prefix), 12)
var compliantStorageName = 'stok${nameSuffix}'
var nonCompliantStorageName = 'stbad${nameSuffix}'

var requiredTags = {
  course: 'az900'
  environment: 'training'
  owner: owner
  costCenter: 'az900-governance'
}

resource requiredTagsAssignment 'Microsoft.Authorization/policyAssignments@2022-06-01' = {
  name: 'az900tag-audit'
  properties: {
    displayName: 'AZ-900 hands-on: required tags audit'
    description: 'environment、owner、costCenter のタグがないリソースを非準拠として表示する。'
    policyDefinitionId: policyDefinitionId
    enforcementMode: 'Default'
    nonComplianceMessages: [
      {
        message: 'environment、owner、costCenter のタグを付けてください。'
      }
    ]
  }
}

resource compliantStorage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: compliantStorageName
  location: location
  tags: union(requiredTags, {
    governanceExample: 'compliant'
  })
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource nonCompliantStorage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: nonCompliantStorageName
  location: location
  tags: {
    course: 'az900'
    environment: 'training'
    governanceExample: 'noncompliant-on-purpose'
  }
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource compliantStorageLock 'Microsoft.Authorization/locks@2020-05-01' = {
  name: 'lock-storage-delete'
  scope: compliantStorage
  properties: {
    level: 'CanNotDelete'
    notes: 'AZ-900 hands-on: delete this lock before deleting the storage account.'
  }
}

output compliantStorageAccountName string = compliantStorage.name
output nonCompliantStorageAccountName string = nonCompliantStorage.name
output policyAssignmentName string = requiredTagsAssignment.name
