import { AlertTriangle, RefreshCw, ShieldAlert } from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import './App.css'
import Header from './components/Header'
import RouteComparison from './components/RouteComparison'
import TripForm from './components/TripForm'
import { analyzeRoutes, getApiErrorMessage, getCorridorForecast, getHealth } from './services/api'

const LOAD_ADVISORY = 'Load weight affects weather risk. Commercial truck road restrictions are not enforced.'
const MAX_CORRIDOR_GEOMETRY_POINTS = 120
const RouteMap = lazy(() => import('./components/RouteMap'))

function compactCorridorGeometry(geometry) {
  const coordinates = geometry?.coordinates || []
  if (coordinates.length <= MAX_CORRIDOR_GEOMETRY_POINTS) return geometry
  const compacted = Array.from({ length: MAX_CORRIDOR_GEOMETRY_POINTS }, (_, index) => {
    const coordinateIndex = Math.round(index * (coordinates.length - 1) / (MAX_CORRIDOR_GEOMETRY_POINTS - 1))
    return coordinates[coordinateIndex]
  })
  return { ...geometry, coordinates: compacted }
}

function App() {
  const [connectionStatus, setConnectionStatus] = useState('checking')
  const [analysis, setAnalysis] = useState(null)
  const [selectedRouteId, setSelectedRouteId] = useState(null)
  const [isLoading, setIsLoading] = useState(false)
  const [requestError, setRequestError] = useState('')
  const [retryPayload, setRetryPayload] = useState(null)
  const [corridorForecast, setCorridorForecast] = useState({ status: 'idle', data: null, error: null })
  const requestController = useRef(null)
  const forecastController = useRef(null)
  const requestVersion = useRef(0)
  const forecastVersion = useRef(0)

  const refreshConnection = useCallback(async () => {
    setConnectionStatus('checking')
    const controller = new AbortController()
    try {
      const result = await getHealth(controller.signal)
      setConnectionStatus(result?.status === 'ok' ? 'connected' : 'offline')
    } catch {
      setConnectionStatus('offline')
    }
  }, [])

  useEffect(() => {
    const initialCheck = window.setTimeout(() => { void refreshConnection() }, 0)
    const interval = window.setInterval(refreshConnection, 30000)
    return () => {
      window.clearTimeout(initialCheck)
      window.clearInterval(interval)
    }
  }, [refreshConnection])

  useEffect(() => () => {
    requestController.current?.abort()
    forecastController.current?.abort()
  }, [])

  const loadCorridorForecast = useCallback(async (analysisResult) => {
    forecastController.current?.abort()
    const controller = new AbortController()
    const version = forecastVersion.current + 1
    forecastVersion.current = version
    forecastController.current = controller
    setCorridorForecast({ status: 'loading', data: null, error: null })
    try {
      const data = await getCorridorForecast({
        routes: analysisResult.routes.map(({ id, geometry }) => ({ id, geometry: compactCorridorGeometry(geometry) })),
        departure_time: analysisResult.departure_time,
        load_weight_lbs: analysisResult.load_weight_lbs,
      }, controller.signal)
      if (version === forecastVersion.current) setCorridorForecast({ status: 'ready', data, error: null })
    } catch (error) {
      if (version !== forecastVersion.current) return
      const message = getApiErrorMessage(error)
      if (message) setCorridorForecast({ status: 'error', data: null, error: message })
    } finally {
      if (version === forecastVersion.current) forecastController.current = null
    }
  }, [])

  const runAnalysis = useCallback(async (payload) => {
    if (requestController.current || isLoading) return
    const controller = new AbortController()
    const version = requestVersion.current + 1
    requestVersion.current = version
    requestController.current = controller
    forecastController.current?.abort()
    forecastController.current = null
    forecastVersion.current += 1
    setCorridorForecast({ status: 'idle', data: null, error: null })
    setRetryPayload(payload)
    setIsLoading(true)
    setRequestError('')
    setRetryPayload(null)
    try {
      const { displayTimeZone, ...apiPayload } = payload
      const result = await analyzeRoutes(apiPayload, controller.signal)
      if (version !== requestVersion.current) return
      setAnalysis({ ...result, displayTimeZone })
      setSelectedRouteId(result.recommendation?.recommended_route_id || result.routes?.[0]?.id || null)
      setConnectionStatus('connected')
      void loadCorridorForecast(result)
    } catch (error) {
      if (version !== requestVersion.current) return
      const message = getApiErrorMessage(error)
      if (message) setRequestError(message)
    } finally {
      if (version === requestVersion.current) {
        requestController.current = null
        setIsLoading(false)
      }
    }
  }, [isLoading, loadCorridorForecast])

  const resetResults = () => {
    requestController.current?.abort()
    requestController.current = null
    requestVersion.current += 1
    forecastController.current?.abort()
    forecastController.current = null
    forecastVersion.current += 1
    setAnalysis(null)
    setSelectedRouteId(null)
    setRequestError('')
    setIsLoading(false)
    setCorridorForecast({ status: 'idle', data: null, error: null })
  }

  const cancelAnalysis = () => {
    requestController.current?.abort()
    requestController.current = null
    requestVersion.current += 1
    forecastController.current?.abort()
    forecastController.current = null
    forecastVersion.current += 1
    setIsLoading(false)
    setCorridorForecast({ status: 'idle', data: null, error: null })
  }

  const runtimeWarnings = analysis?.warnings?.filter((warning) => warning !== LOAD_ADVISORY) || []

  return (
    <div className="app-shell">
      <Header connectionStatus={connectionStatus} onRefreshConnection={refreshConnection} />
      <main className="dashboard-layout">
        <aside className="sidebar">
          <TripForm onAnalyze={runAnalysis} onResetResults={resetResults} onCancel={cancelAnalysis} isLoading={isLoading} />
          {requestError && (
            <section className="request-error" role="alert">
              <AlertTriangle size={19} />
              <div><strong>Analysis unavailable</strong><p>{requestError}</p></div>
              {retryPayload && <button type="button" onClick={() => runAnalysis(retryPayload)} disabled={isLoading}><RefreshCw size={14} /> Retry</button>}
            </section>
          )}
          {runtimeWarnings.length > 0 && <section className="analysis-warnings" aria-label="Analysis warnings"><AlertTriangle size={18} /><div>{runtimeWarnings.map((warning) => <p key={warning}>{warning}</p>)}</div></section>}
          <RouteComparison analysis={analysis} selectedRouteId={selectedRouteId} onSelect={setSelectedRouteId} isLoading={isLoading} />
          <section className="advisory" aria-label="Routing advisory">
            <ShieldAlert size={19} aria-hidden="true" />
            <div><strong>Planning advisory</strong><p>{LOAD_ADVISORY}</p></div>
          </section>
        </aside>
        <Suspense fallback={<section className="map-panel" aria-label="Interactive route map"><div className="map-loading-state" role="status"><span className="map-loader" /><strong>Loading interactive mapâ€¦</strong></div></section>}>
          <RouteMap analysis={analysis} selectedRouteId={selectedRouteId} onSelectRoute={setSelectedRouteId} isLoading={isLoading} corridorForecast={corridorForecast} onRetryForecast={() => analysis && loadCorridorForecast(analysis)} />
        </Suspense>
      </main>
    </div>
  )
}

export default App
