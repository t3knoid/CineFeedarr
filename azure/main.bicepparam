// Values for main.bicep. No secrets here: the build token is read from the BUILD_TOKEN environment
// variable when you deploy (docs/usage.md, section 5).
using 'main.bicep'

param name = 'CineFeedarr'
param location = 'eastus2'
param domain = 'cinefeedarr.app'
param bindDomains = true
param buildToken = readEnvironmentVariable('BUILD_TOKEN')
