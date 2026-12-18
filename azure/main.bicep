// CineFeedarr on Azure Static Web Apps (Free plan): the Static Web App, its app settings and its
// custom domains. Deploy with main.bicepparam; see docs/usage.md, section 5.
//
// Not managed here: the DNS records (they live at the DNS provider), the deployment token (read it
// with `az staticwebapp secrets list`), and the site's content (the workflow's `deploy` step).

@description('Name of the Static Web App.')
param name string = 'CineFeedarr'

@description('Region for the Static Web App and its managed Function.')
@allowed([
  'centralus'
  'eastus2'
  'westus2'
  'westeurope'
  'eastasia'
])
param location string = 'eastus2'

@description('Apex custom domain. www.<domain> is bound as well.')
param domain string = 'cinefeedarr.app'

@description('Bind the custom domains. Set false on a new Static Web App until the DNS records exist: Azure waits for validation, so binding before DNS is set up stalls the deployment.')
param bindDomains bool = true

@description('Token the Function requires on /api/internal/catalog-db (DB-7). The same value as the BUILD_TOKEN GitHub secret.')
@secure()
param buildToken string

@description('Tags applied to the Static Web App.')
param tags object = {
  app: 'cinefeedarr'
}

resource site 'Microsoft.Web/staticSites@2025-03-01' = {
  name: name
  location: location
  tags: tags
  sku: {
    name: 'Free'
    tier: 'Free'
  }
  properties: {
    // `deploy` always targets production, so preview environments aren't used.
    stagingEnvironmentPolicy: 'Disabled'
    // Apply the staticwebapp.config.json that each deploy uploads.
    allowConfigFileUpdates: true
  }
}

// Replaces all of the app's settings on every deployment: every setting must be listed here.
resource appSettings 'Microsoft.Web/staticSites/config@2025-03-01' = {
  parent: site
  name: 'appsettings'
  properties: {
    BUILD_TOKEN: buildToken
  }
}

// The apex can't have a plain CNAME, so it's validated with a TXT record.
resource apexDomain 'Microsoft.Web/staticSites/customDomains@2025-03-01' = if (bindDomains) {
  parent: site
  name: domain
  properties: {
    validationMethod: 'dns-txt-token'
  }
}

// www is validated through its CNAME to the default host name. Behind Cloudflare, keep the record
// DNS only (not proxied) while it validates.
resource wwwDomain 'Microsoft.Web/staticSites/customDomains@2025-03-01' = if (bindDomains) {
  parent: site
  name: 'www.${domain}'
  properties: {
    validationMethod: 'cname-delegation'
  }
}

@description('Default host name: the target of the custom domains\' CNAME records.')
output defaultHostname string = site.properties.defaultHostname
