targetScope = 'subscription'

@minLength(3)
@maxLength(8)
@description('リソース名に使う短い接頭辞。rg-<prefix> に使う。既定では rg-az900gov になる')
param prefix string = 'az900gov'

@description('リソースを作るAzureリージョン')
param location string = deployment().location

@minLength(1)
@maxLength(64)
@description('ownerタグに入れる値。メールアドレスや個人を特定できる値は避ける')
param owner string = 'az900-learner'

var commonTags = {
  course: 'az900'
  environment: 'training'
  owner: owner
  costCenter: 'az900-governance'
}

resource rg 'Microsoft.Resources/resourceGroups@2022-09-01' = {
  name: 'rg-${prefix}'
  location: location
  tags: commonTags
}

resource requiredTagsAuditDefinition 'Microsoft.Authorization/policyDefinitions@2021-06-01' = {
  name: 'az900-required-tags-audit'
  properties: {
    displayName: 'AZ-900 hands-on: required tags audit'
    description: 'environment、owner、costCenter のいずれかのタグがないリソースを監査する。'
    policyType: 'Custom'
    mode: 'Indexed'
    metadata: {
      version: '1.0.0'
      category: 'Tags'
    }
    policyRule: {
      if: {
        anyOf: [
          {
            field: 'tags[\'environment\']'
            exists: 'false'
          }
          {
            field: 'tags[\'owner\']'
            exists: 'false'
          }
          {
            field: 'tags[\'costCenter\']'
            exists: 'false'
          }
        ]
      }
      then: {
        effect: 'audit'
      }
    }
  }
}

module governance 'governance.bicep' = {
  name: 'governance-${prefix}'
  scope: rg
  params: {
    location: location
    prefix: prefix
    owner: owner
    policyDefinitionId: requiredTagsAuditDefinition.id
  }
}

output resourceGroupName string = rg.name
output compliantStorageAccountName string = governance.outputs.compliantStorageAccountName
output nonCompliantStorageAccountName string = governance.outputs.nonCompliantStorageAccountName
output policyAssignmentName string = governance.outputs.policyAssignmentName
output policyAssignmentScope string = rg.id
output policyDefinitionName string = requiredTagsAuditDefinition.name
