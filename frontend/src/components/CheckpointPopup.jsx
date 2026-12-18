import { formatDateTime, formatMiles, formatRouteName, riskMeta } from '../utils/formatters'

function row(label, value) {
  const item = document.createElement('div')
  const key = document.createElement('span')
  const detail = document.createElement('strong')
  key.textContent = label
  detail.textContent = value
  item.append(key, detail)
  return item
}

export function createCheckpointPopup(checkpoint, routeId) {
  const root = document.createElement('section')
  root.className = 'checkpoint-popup'
  const title = document.createElement('h3')
  title.textContent = `${formatRouteName(routeId)} checkpoint`
  const risk = document.createElement('p')
  const meta = riskMeta(checkpoint.risk_level)
  risk.className = 'popup-risk'
  risk.style.color = meta.color
  risk.textContent = `Risk: ${meta.label}`
  root.append(title, risk, row('ETA', formatDateTime(checkpoint.eta, checkpoint.displayTimeZone)), row('Distance', formatMiles(checkpoint.cumulative_distance_meters / 1609.344, 1)))

  if (checkpoint.weather) {
    root.append(
      row('Wind', `${checkpoint.weather.wind_mph} mph`),
      row('Rain', `${checkpoint.weather.rain_inches_per_hour} in/hr`),
      row('Snow', `${checkpoint.weather.snowfall_inches_per_hour} in/hr`),
    )
  } else {
    root.append(row('Weather', 'Unavailable'))
  }
  if (checkpoint.risk_reasons?.length) {
    const reasons = document.createElement('p')
    reasons.className = 'popup-reasons'
    reasons.textContent = checkpoint.risk_reasons.join(' ')
    root.append(reasons)
  }
  return root
}
