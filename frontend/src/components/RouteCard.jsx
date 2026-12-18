import { AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, Clock3, MapPin, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { formatDateTime, formatDuration, formatMiles, formatPercent, formatRiskAverage, riskMeta } from '../utils/formatters'

const distribution = [
  ['low_miles', 'LOW'],
  ['moderate_miles', 'MODERATE'],
  ['high_miles', 'HIGH'],
  ['severe_miles', 'SEVERE'],
  ['no_travel_miles', 'NO_TRAVEL'],
  ['unknown_miles', 'UNKNOWN'],
]

export default function RouteCard({ route, index, selected, recommended, onSelect, timeZone }) {
  const [expanded, setExpanded] = useState(false)
  const maximum = riskMeta(route.maximum_risk)
  const isBlocked = route.no_travel_miles > 0 || !route.recommendation_eligibility?.eligible
  const totalMiles = route.distance_miles || 1

  return (
    <article className={`route-card ${selected ? 'selected' : ''} ${isBlocked ? 'restricted' : ''}`} aria-label={`Route ${index + 1}`}>
      <div className="route-card-topline">
        <div className="route-title">
          <span className="route-number">Route {index + 1}</span>
          {recommended && <span className="recommended-badge"><CheckCircle2 size={13} /> Recommended</span>}
        </div>
        <span className="risk-pill" style={{ '--risk-color': maximum.color }}>{maximum.label}</span>
      </div>

      <div className="route-metrics">
        <div><MapPin size={15} aria-hidden="true" /><strong>{formatMiles(route.distance_miles)}</strong><span>Distance</span></div>
        <div><Clock3 size={15} aria-hidden="true" /><strong>{formatDuration(route.duration_seconds)}</strong><span>Travel time</span></div>
      </div>
      <p className="arrival-time">Arrives {formatDateTime(route.arrival_time, timeZone)}</p>

      <div className="risk-distribution" aria-label="Risk distribution by route distance">
        {distribution.map(([field, level]) => {
          const value = Number(route[field] || 0)
          if (value <= 0) return null
          return <span key={field} title={`${riskMeta(level).label}: ${formatMiles(value, 1)}`} style={{ width: `${(value / totalMiles) * 100}%`, backgroundColor: riskMeta(level).color }} />
        })}
      </div>
      <div className="route-risk-summary">
        <span>Severe <strong>{formatMiles(route.severe_miles, 1)}</strong></span>
        <span>High <strong>{formatMiles(route.high_miles, 1)}</strong></span>
        <span>Weather <strong>{formatPercent(route.weather_coverage_percentage)}</strong></span>
      </div>

      {isBlocked && <p className="route-alert"><ShieldAlert size={15} /> {route.recommendation_eligibility?.reason || 'Automatic recommendation is unavailable.'}</p>}
      <div className="route-card-actions">
        <button className="select-route-button" type="button" onClick={() => onSelect(route.id)} aria-pressed={selected}>
          {selected ? 'Selected on map' : 'Select route'}
        </button>
        <button className="details-button" type="button" onClick={() => setExpanded((value) => !value)} aria-expanded={expanded}>
          Risk details {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
        </button>
      </div>

      {expanded && (
        <div className="route-details">
          <dl>
            <div><dt>Low</dt><dd>{formatMiles(route.low_miles, 1)}</dd></div>
            <div><dt>Moderate</dt><dd>{formatMiles(route.moderate_miles, 1)}</dd></div>
            <div><dt>High</dt><dd>{formatMiles(route.high_miles, 1)}</dd></div>
            <div><dt>Severe</dt><dd>{formatMiles(route.severe_miles, 1)}</dd></div>
            <div><dt>No travel</dt><dd>{formatMiles(route.no_travel_miles, 1)}</dd></div>
            <div><dt>Average score</dt><dd>{formatRiskAverage(route.distance_weighted_average_risk)}</dd></div>
          </dl>
          {route.warnings?.length > 0 && <ul className="warning-list">{route.warnings.map((warning) => <li key={warning}><AlertTriangle size={14} />{warning}</li>)}</ul>}
        </div>
      )}
    </article>
  )
}
