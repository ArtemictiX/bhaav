// Run only for the split-origin hosted build. Local development uses the Vite proxy.
const configured = process.env.VITE_API_BASE_URL?.trim()
let api
try {
  api = new URL(configured)
} catch {
  throw new Error('Set VITE_API_BASE_URL to the HTTPS origin of the deployed BHAAV API.')
}
if (api.protocol !== 'https:' || api.hostname.includes('*') || ![api.origin, api.origin + '/'].includes(configured)
    || ['localhost', '127.0.0.1', '[::1]'].includes(api.hostname)) {
  throw new Error('VITE_API_BASE_URL must be an HTTPS origin without a path, credentials or query.')
}
