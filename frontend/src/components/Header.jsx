import { Activity, Route } from 'lucide-react'

export default function Header({ connectionStatus, onRefreshConnection }) {
  const connected = connectionStatus === 'connected'
  const checking = connectionStatus === 'checking'
  const label = checking ? 'Checking backend' : connected ? 'Backend connected' : 'Backend unavailable'

  return (
    <header className="app-header">
      <div className="brand" aria-label="RouteGuard — Weather-Aware Truck Routing">
        <span className="brand-mark" aria-hidden="true"><Route size={21} strokeWidth={2.4} /></span>
        <span>
          <strong>RouteGuard</strong>
          <small>Weather-Aware Truck Routing</small>
        </span>
      </div>
      <button className={`connection-status ${connectionStatus}`} type="button" onClick={onRefreshConnection}>
        <Activity size={15} aria-hidden="true" />
        <span>{label}</span>
      </button>
    </header>
  )
}
