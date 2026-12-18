import axios from 'axios'

const baseURL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

const client = axios.create({
  baseURL,
  timeout: 90000,
  headers: { 'Content-Type': 'application/json' },
})

export async function getHealth(signal) {
  const { data } = await client.get('/api/health/', { signal })
  return data
}

export async function analyzeRoutes(payload, signal) {
  const { data } = await client.post('/api/routes/analyze/', payload, { signal })
  return data
}

export async function getCorridorForecast(payload, signal) {
  const { data } = await client.post('/api/routes/corridor-forecast/', payload, { signal })
  return data
}

export function getApiErrorMessage(error) {
  if (error?.code === 'ERR_CANCELED' || axios.isCancel(error)) {
    return null
  }
  if (error?.response?.data?.detail) {
    return error.response.data.detail
  }
  if (error?.code === 'ECONNABORTED') {
    return 'The analysis timed out. OSRM or weather providers may be slow; try again.'
  }
  if (error?.response?.status >= 500) {
    return 'A routing or weather provider could not complete the analysis. Try again shortly.'
  }
  return 'Unable to reach the RouteGuard backend. Check that it is running and retry.'
}

export { baseURL }
