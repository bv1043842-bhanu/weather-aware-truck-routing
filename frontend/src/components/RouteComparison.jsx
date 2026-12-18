import { AlertTriangle, CheckCircle2, LoaderCircle, Route as RouteIcon } from 'lucide-react'
import RouteCard from './RouteCard'
import { formatRouteName } from '../utils/formatters'

export default function RouteComparison({ analysis, selectedRouteId, onSelect, isLoading }) {
  if (isLoading) {
    return <section className="results-section" aria-live="polite"><div className="analysis-loading"><LoaderCircle size={20} className="spin" /><div><strong>Analyzing live route data</strong><span>Routing, ETA and checkpoint forecasts can take a moment.</span></div></div><div className="skeleton-card" /><div className="skeleton-card" /></section>
  }
  if (!analysis) {
    return <section className="results-section empty-results"><RouteIcon size={22} /><h2>Routes appear here</h2><p>Configure a trip to compare live OSRM routes and checkpoint weather risks.</p></section>
  }
  if (!analysis.routes?.length) {
    return <section className="results-section empty-results"><AlertTriangle size={22} /><h2>No routes available</h2><p>The routing provider did not return a usable route for this trip.</p></section>
  }

  const recommendation = analysis.recommendation
  return (
    <section className="results-section" aria-live="polite" aria-label="Route comparison">
      <div className="results-heading"><div><p className="eyebrow">Live route comparison</p><h2>{analysis.routes.length} route{analysis.routes.length === 1 ? '' : 's'} found</h2><p className="results-timezone">Arrival times shown in {analysis.displayTimeZone || 'UTC'}.</p></div></div>
      <div className={`recommendation-panel ${recommendation?.status === 'recommended' ? 'positive' : 'warning'}`}>
        {recommendation?.status === 'recommended' ? <CheckCircle2 size={18} /> : <AlertTriangle size={18} />}
        <div><strong>{recommendation?.status === 'recommended' ? `Recommended: ${formatRouteName(recommendation.recommended_route_id)}` : 'No automatic recommendation'}</strong><p>{recommendation?.recommendation_reason}</p></div>
      </div>
      <div className="route-card-list">
        {analysis.routes.map((route, index) => <RouteCard key={route.id} route={route} index={index} selected={route.id === selectedRouteId} recommended={route.id === recommendation?.recommended_route_id} onSelect={onSelect} timeZone={analysis.displayTimeZone} />)}
      </div>
    </section>
  )
}
