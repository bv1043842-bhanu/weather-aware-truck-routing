export const RISK_META = {
  LOW: { label: 'Low', color: '#16835f' },
  MODERATE: { label: 'Moderate', color: '#c49017' },
  HIGH: { label: 'High', color: '#d76a1f' },
  SEVERE: { label: 'Severe', color: '#c63b3b' },
  NO_TRAVEL: { label: 'No travel', color: '#7f1d1d' },
  UNKNOWN: { label: 'Unknown', color: '#64748b' },
}

export function riskMeta(level) {
  return RISK_META[level] || RISK_META.UNKNOWN
}

export function formatMiles(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return `${Number(value).toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits })} mi`
}

export function formatDuration(seconds) {
  if (!Number.isFinite(Number(seconds))) return '—'
  const totalMinutes = Math.round(Number(seconds) / 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return hours ? `${hours}h ${minutes}m` : `${minutes}m`
}

export function formatDateTime(value, timeZone = 'UTC') {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone,
    timeZoneName: 'short',
  }).format(date)
}

export function formatRouteName(routeId) {
  if (typeof routeId === 'string' && routeId.startsWith('route-')) {
    return `Route ${routeId.slice('route-'.length)}`
  }
  return routeId || 'Route'
}

export function formatPercent(value) {
  if (!Number.isFinite(Number(value))) return '—'
  return `${Number(value).toFixed(0)}%`
}

export function formatRiskAverage(value) {
  return Number.isFinite(Number(value)) ? Number(value).toFixed(2) : 'Unverified'
}

export function nextFutureHour() {
  const next = new Date()
  next.setMinutes(0, 0, 0)
  next.setHours(next.getHours() + 1)
  const date = [next.getFullYear(), String(next.getMonth() + 1).padStart(2, '0'), String(next.getDate()).padStart(2, '0')].join('-')
  const time = `${String(next.getHours()).padStart(2, '0')}:00`
  return { date, time }
}
