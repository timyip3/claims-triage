targetScope = 'subscription'

@description('Azure region for resources')
param location string

@description('Unique deployment suffix')
param environmentName string

var tags = {
  'azd-env-name': environmentName
}

output AZURE_LOCATION string = location
output RESOURCE_GROUP_ID string = '/subscriptions/${subscription().subscriptionId}/resourceGroups/${environmentName}'

