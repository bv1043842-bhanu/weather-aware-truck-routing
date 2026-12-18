import 'maplibre-gl/dist/maplibre-gl.css'
import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, Maximize2, RefreshCw } from 'lucide-react'
import { maplibregl } from '../services/maplibre'
import { createCheckpointPopup } from './CheckpointPopup'
import ForecastPanel from './ForecastPanel'
import RiskLegend from './RiskLegend'

const EMPTY_COLLECTION = { type: 'FeatureCollection', features: [] }
const CARTO_STYLE_URL = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'
const RISK_COLORS = {
  LOW: '#16835f',
  MODERATE: '#c49017',
  HIGH: '#d76a1f',
  SEVERE: '#c63b3b',
  NO_TRAVEL: '#7f1d1d',
  UNKNOWN: '#64748b',
}

function collection(features) {
  return { type: 'FeatureCollection', features }
}

function isValidCoordinate(coordinate) {
  return Array.isArray(coordinate)
    && coordinate.length >= 2
    && Number.isFinite(Number(coordinate[0]))
    && Number.isFinite(Number(coordinate[1]))
    && Math.abs(Number(coordinate[0])) <= 180
    && Math.abs(Number(coordinate[1])) <= 90
}

function routeCoordinates(analysis) {
  return (analysis?.routes || []).flatMap((route) => route.geometry?.type === 'LineString'
    ? route.geometry.coordinates.filter(isValidCoordinate)
    : [])
}

function fitRoutes(map, analysis, duration = 500) {
  const coordinates = routeCoordinates(analysis)
  if (coordinates.length < 2) return false
  const container = map.getContainer()
  const width = container.clientWidth
  const height = container.clientHeight
  if (width < 1 || height < 1) return false
  const bounds = new maplibregl.LngLatBounds()
  coordinates.forEach(([longitude, latitude]) => bounds.extend({ lng: Number(longitude), lat: Number(latitude) }))
  const compact = width < 640
  const leftPadding = compact ? 64 : Math.min(375, Math.max(96, Math.round(width * 0.30)))
  const padding = { top: 88, right: compact ? 64 : 76, bottom: 76, left: leftPadding }
  map.resize()
  window.requestAnimationFrame(() => {
    if (!map.isStyleLoaded()) return
    map.fitBounds(bounds, {
      // The sidebar is outside this map instance; the extra left padding reserves
      // space for the in-map forecast panel without obscuring the route.
      padding,
      maxZoom: 10,
      duration,
    })
  })
  return true
}

function routeFeatures(routes, selectedRouteId, recommendedRouteId) {
  return collection(routes.map((route, index) => ({
    type: 'Feature',
    properties: {
      routeId: route.id,
      stroke: route.id === selectedRouteId ? '#0f766e' : route.id === recommendedRouteId ? '#155e75' : ['#64748b', '#7c3aed', '#a16207'][index % 3],
      selected: route.id === selectedRouteId ? 1 : 0,
      recommended: route.id === recommendedRouteId ? 1 : 0,
    },
    geometry: route.geometry,
  })))
}

function checkpointFeatures(routes, displayTimeZone) {
  return collection(routes.flatMap((route, routeIndex) => route.checkpoints.map((checkpoint) => ({
    type: 'Feature',
    properties: {
      routeId: route.id,
      routeLabel: `Route ${routeIndex + 1}`,
      checkpoint: JSON.stringify({ ...checkpoint, displayTimeZone }),
      riskLevel: checkpoint.risk_level || 'UNKNOWN',
    },
    geometry: { type: 'Point', coordinates: checkpoint.coordinate },
  }))))
}

function squaredDistanceToSegment(point, start, end) {
  const latitudeScale = Math.cos((point[1] * Math.PI) / 180)
  const px = point[0] * latitudeScale
  const py = point[1]
  const sx = start[0] * latitudeScale
  const sy = start[1]
  const ex = end[0] * latitudeScale
  const ey = end[1]
  const dx = ex - sx
  const dy = ey - sy
  const length = dx * dx + dy * dy
  const fraction = length ? Math.max(0, Math.min(1, ((px - sx) * dx + (py - sy) * dy) / length)) : 0
  const rx = sx + fraction * dx
  const ry = sy + fraction * dy
  return { distance: (px - rx) ** 2 + (py - ry) ** 2, index: 0 }
}

function locateCheckpoint(coordinates, target, startIndex) {
  let closest = { distance: Number.POSITIVE_INFINITY, index: startIndex }
  for (let index = startIndex; index < coordinates.length - 1; index += 1) {
    const result = squaredDistanceToSegment(target, coordinates[index], coordinates[index + 1])
    if (result.distance < closest.distance) closest = { ...result, index }
  }
  return closest
}

function removeAdjacentDuplicates(coordinates) {
  return coordinates.filter((coordinate, index) => index === 0 || coordinate[0] !== coordinates[index - 1][0] || coordinate[1] !== coordinates[index - 1][1])
}

function riskSegmentFeatures(routes) {
  const features = []
  routes.forEach((route) => {
    const coordinates = route.geometry?.coordinates || []
    if (coordinates.length < 2) return
    const locations = []
    let cursor = 0
    route.checkpoints.forEach((checkpoint) => {
      const location = locateCheckpoint(coordinates, checkpoint.coordinate, cursor)
      cursor = location.index
      locations.push(location)
    })
    route.segment_risks?.forEach((segment) => {
      const start = route.checkpoints[segment.start_checkpoint_index]
      const end = route.checkpoints[segment.end_checkpoint_index]
      const startLocation = locations[segment.start_checkpoint_index]
      const endLocation = locations[segment.end_checkpoint_index]
      if (!start || !end || !startLocation || !endLocation) return
      const middle = coordinates.slice(startLocation.index + 1, endLocation.index + 1)
      const segmentCoordinates = removeAdjacentDuplicates([start.coordinate, ...middle, end.coordinate])
      if (segmentCoordinates.length < 2) return
      features.push({
        type: 'Feature',
        properties: { routeId: route.id, riskLevel: segment.risk_level || 'UNKNOWN' },
        geometry: { type: 'LineString', coordinates: segmentCoordinates },
      })
    })
  })
  return collection(features)
}

function corridorWeatherFeatures(forecast, hour, mode) {
  const frame = forecast?.frames?.[hour]
  if (!frame) return EMPTY_COLLECTION
  const locations = new Map(forecast.sampling_points.map((point) => [point.id, point.coordinate]))
  const features = frame.points.flatMap((point) => {
    const coordinate = locations.get(point.id)
    const value = mode === 'risk' ? point.risk_score : point[`${mode}_mph`] ?? point[mode === 'rain' ? 'rain_inches_per_hour' : 'snowfall_inches_per_hour']
    if (!point.available || !coordinate || !Number.isFinite(Number(value))) return []
    const intensity = weatherIntensity(mode, Number(value))
    return [{
      type: 'Feature',
      properties: { intensity, riskLevel: point.risk_level || 'UNKNOWN', value: Number(value) },
      geometry: { type: 'Point', coordinates: coordinate },
    }]
  })
  return collection(features)
}

function weatherIntensity(mode, value) {
  if (mode === 'risk') return Math.min(1, (value + 1) / 5)
  if (mode === 'wind') return Math.min(1, value / 60)
  if (mode === 'rain') return Math.min(1, value / 1.1)
  return Math.min(1, value / 3.1)
}

function colorScale(mode, input, transparentAtZero = false) {
  const palettes = {
    risk: ['#16835f', '#d5a31a', '#df711f', '#c63b3b', '#7f1d1d'],
    wind: ['#0f766e', '#2296a8', '#d5a31a', '#c63b3b', '#7f1d1d'],
    rain: ['#d6eef6', '#55a8c8', '#27739c', '#274b87', '#4b2c75'],
    snow: ['#dff3f8', '#8bc6dc', '#4f91c0', '#5966a8', '#4b2c75'],
  }
  const [first, second, third, fourth, fifth] = palettes[mode]
  if (transparentAtZero) {
    return ['interpolate', ['linear'], input, 0, 'rgba(0, 0, 0, 0)', 0.03, first, 0.25, second, 0.5, third, 0.75, fourth, 1, fifth]
  }
  return ['interpolate', ['linear'], input, 0, first, 0.25, second, 0.5, third, 0.75, fourth, 1, fifth]
}

function updateWeatherStyle(map, settings, visible) {
  if (!map.getLayer('corridor-heatmap') || !map.getLayer('corridor-weather-points')) return
  const visibility = visible ? 'visible' : 'none'
  map.setLayoutProperty('corridor-heatmap', 'visibility', visibility)
  map.setLayoutProperty('corridor-weather-points', 'visibility', visibility)
  if (!visible) return
  map.setPaintProperty('corridor-heatmap', 'heatmap-opacity', settings.opacity * 0.58)
  map.setPaintProperty('corridor-heatmap', 'heatmap-color', colorScale(settings.mode, ['heatmap-density'], true))
  map.setPaintProperty('corridor-weather-points', 'circle-opacity', settings.opacity)
  map.setPaintProperty('corridor-weather-points', 'circle-color', settings.mode === 'risk'
    ? ['match', ['get', 'riskLevel'], 'LOW', RISK_COLORS.LOW, 'MODERATE', RISK_COLORS.MODERATE, 'HIGH', RISK_COLORS.HIGH, 'SEVERE', RISK_COLORS.SEVERE, 'NO_TRAVEL', RISK_COLORS.NO_TRAVEL, RISK_COLORS.UNKNOWN]
    : colorScale(settings.mode, ['get', 'intensity']))
}

function updateMarkers(map, markerRef, analysis) {
  markerRef.current.forEach((marker) => marker.remove())
  markerRef.current = []
  if (!analysis?.origin?.coordinate || !analysis?.destination?.coordinate) return
  [[analysis.origin.coordinate, 'O', 'Origin', 'origin'], [analysis.destination.coordinate, 'D', 'Destination', 'destination']].forEach(([coordinate, label, title, kind]) => {
    const element = document.createElement('button')
    element.type = 'button'
    element.className = `endpoint-marker endpoint-marker-${kind}`
    element.textContent = label
    element.title = title
    markerRef.current.push(new maplibregl.Marker({ element, anchor: 'center' }).setLngLat(coordinate).addTo(map))
  })
}

export default function RouteMap({ analysis, selectedRouteId, onSelectRoute, isLoading, corridorForecast, onRetryForecast }) {
  const mapContainer = useRef(null)
  const mapRef = useRef(null)
  const markerRef = useRef([])
  const popupRef = useRef(null)
  const selectRouteRef = useRef(onSelectRoute)
  const fittedAnalysisRef = useRef({ map: null, analysis: null })
  const [mapReady, setMapReady] = useState(false)
  const [mapError, setMapError] = useState(null)
  const [mapAttempt, setMapAttempt] = useState(0)
  const [forecastSettings, setForecastSettings] = useState({ forecastId: null, hour: 0, mode: 'risk', enabled: false, opacity: 0.7 })

  const updateForecastSettings = useCallback((settings) => setForecastSettings(settings), [])
  const retryMap = useCallback(() => setMapAttempt((attempt) => attempt + 1), [])
  const handleFitRoutes = useCallback(() => {
    const map = mapRef.current
    if (!mapReady || !map || !map.isStyleLoaded()) return
    fitRoutes(map, analysis)
  }, [analysis, mapReady])

  useEffect(() => {
    selectRouteRef.current = onSelectRoute
  }, [onSelectRoute])

  useEffect(() => {
    if (!mapContainer.current) return undefined

    let disposed = false
    let resizeObserver
    let map
    setMapReady(false)
    setMapError(null)

    const reportInitializationError = (error) => {
      if (disposed || mapRef.current !== map) return
      const detail = error instanceof Error ? error.message : String(error || 'Unknown MapLibre error')
      setMapError(detail)
      setMapReady(false)
    }

    const reportSynchronousError = (error) => {
      const detail = error instanceof Error ? error.message : 'MapLibre could not start.'
      window.requestAnimationFrame(() => {
        if (!disposed) setMapError(detail)
      })
    }

    try {
      map = new maplibregl.Map({
        container: mapContainer.current,
        style: CARTO_STYLE_URL,
        center: [-95.7, 39.8],
        zoom: 3.4,
        attributionControl: false,
      })
    } catch (error) {
      reportSynchronousError(error)
      return undefined
    }

    mapRef.current = map
    fittedAnalysisRef.current = { map: null, analysis: null }
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right')
    map.addControl(new maplibregl.FullscreenControl(), 'top-right')
    map.addControl(new maplibregl.AttributionControl({ compact: true }))
    map.on('error', (event) => {
      // A missing glyph or tile after style load is non-fatal. Before then, surface
      // the actual startup error instead of leaving the user with an empty panel.
      if (!map.isStyleLoaded()) reportInitializationError(event.error)
    })

    map.on('load', () => {
      if (disposed || mapRef.current !== map) return
      try {
        map.addSource('routes', { type: 'geojson', data: EMPTY_COLLECTION })
        map.addSource('risk-segments', { type: 'geojson', data: EMPTY_COLLECTION })
        map.addSource('checkpoints', { type: 'geojson', data: EMPTY_COLLECTION })
        map.addSource('corridor-weather', { type: 'geojson', data: EMPTY_COLLECTION })
        map.addLayer({ id: 'corridor-heatmap', type: 'heatmap', source: 'corridor-weather', layout: { visibility: 'none' }, paint: { 'heatmap-weight': ['get', 'intensity'], 'heatmap-intensity': 1, 'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 3, 20, 5, 27, 7, 34, 9, 40], 'heatmap-opacity': 0.5, 'heatmap-color': colorScale('risk', ['heatmap-density'], true) } })
        map.addLayer({ id: 'corridor-weather-points', type: 'circle', source: 'corridor-weather', layout: { visibility: 'none' }, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 3, 5, 4, 7, 5, 9, 6], 'circle-color': RISK_COLORS.LOW, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5, 'circle-opacity': 0.7 } })
        map.addLayer({ id: 'routes-outline', type: 'line', source: 'routes', paint: { 'line-color': '#ffffff', 'line-width': 8, 'line-opacity': 0.9 } })
        map.addLayer({ id: 'recommended-route-halo', type: 'line', source: 'routes', filter: ['==', ['get', 'recommended'], 1], paint: { 'line-color': '#155e75', 'line-width': 9, 'line-opacity': 0.7 } })
        map.addLayer({ id: 'routes-line', type: 'line', source: 'routes', paint: { 'line-color': ['get', 'stroke'], 'line-width': ['case', ['==', ['get', 'selected'], 1], 5, 3], 'line-opacity': ['case', ['==', ['get', 'selected'], 1], 0.94, 0.68] } })
        map.addLayer({ id: 'risk-segments-line', type: 'line', source: 'risk-segments', paint: { 'line-color': ['match', ['get', 'riskLevel'], 'LOW', RISK_COLORS.LOW, 'MODERATE', RISK_COLORS.MODERATE, 'HIGH', RISK_COLORS.HIGH, 'SEVERE', RISK_COLORS.SEVERE, 'NO_TRAVEL', RISK_COLORS.NO_TRAVEL, RISK_COLORS.UNKNOWN], 'line-width': 5, 'line-opacity': 0.94 } })
        map.addLayer({ id: 'checkpoints-circle', type: 'circle', source: 'checkpoints', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 2, 5, 3, 7, 5, 9, 6], 'circle-opacity': ['interpolate', ['linear'], ['zoom'], 3, 0.6, 5, 0.78, 7, 1], 'circle-color': ['match', ['get', 'riskLevel'], 'LOW', RISK_COLORS.LOW, 'MODERATE', RISK_COLORS.MODERATE, 'HIGH', RISK_COLORS.HIGH, 'SEVERE', RISK_COLORS.SEVERE, 'NO_TRAVEL', RISK_COLORS.NO_TRAVEL, RISK_COLORS.UNKNOWN], 'circle-stroke-width': 2, 'circle-stroke-color': '#ffffff' } })

        const selectFeatureRoute = (event) => {
          const routeId = event.features?.[0]?.properties?.routeId
          if (routeId) selectRouteRef.current(routeId)
        }
        map.on('click', 'routes-line', selectFeatureRoute)
        map.on('click', 'risk-segments-line', selectFeatureRoute)
        map.on('click', 'checkpoints-circle', (event) => {
          const feature = event.features?.[0]
          if (!feature) return
          try {
            const checkpoint = JSON.parse(feature.properties.checkpoint)
            popupRef.current?.remove()
            popupRef.current = new maplibregl.Popup({ closeButton: true, maxWidth: '310px', offset: 10 })
              .setLngLat(event.lngLat)
              .setDOMContent(createCheckpointPopup(checkpoint, feature.properties.routeLabel || feature.properties.routeId))
              .addTo(map)
          } catch {
            // Ignore a malformed checkpoint feature without interrupting map interactions.
          }
        })
        ;['routes-line', 'risk-segments-line', 'checkpoints-circle'].forEach((layer) => {
          map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer' })
          map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = '' })
        })
        if (typeof ResizeObserver !== 'undefined') {
          resizeObserver = new ResizeObserver(() => map.resize())
          resizeObserver.observe(mapContainer.current)
        }
        window.requestAnimationFrame(() => map.resize())
        setMapError(null)
        setMapReady(true)
      } catch (error) {
        reportInitializationError(error)
      }
    })
    return () => {
      disposed = true
      resizeObserver?.disconnect()
      popupRef.current?.remove()
      map.remove()
      if (mapRef.current === map) mapRef.current = null
    }
  }, [mapAttempt])

  useEffect(() => {
    const map = mapRef.current
    if (!mapReady || !map || !map.isStyleLoaded()) return
    const routes = analysis?.routes || []
    const selected = selectedRouteId || routes[0]?.id || ''
    const recommended = analysis?.recommendation?.recommended_route_id
    map.getSource('routes')?.setData(routeFeatures(routes, selected, recommended))
    map.getSource('risk-segments')?.setData(riskSegmentFeatures(routes))
    map.getSource('checkpoints')?.setData(checkpointFeatures(routes, analysis?.displayTimeZone))
    map.setFilter('risk-segments-line', ['==', ['get', 'routeId'], selected])
    map.setFilter('checkpoints-circle', ['==', ['get', 'routeId'], selected])
  }, [analysis, mapReady, selectedRouteId])

  useEffect(() => {
    const map = mapRef.current
    if (!mapReady || !map || !map.isStyleLoaded()) return
    const forecast = corridorForecast?.data
    const active = forecast && forecastSettings.forecastId === forecast.departure_time ? forecastSettings : null
    map.getSource('corridor-weather')?.setData(active?.enabled ? corridorWeatherFeatures(forecast, active.hour, active.mode) : EMPTY_COLLECTION)
    updateWeatherStyle(map, active || { mode: 'risk', opacity: 0.7 }, Boolean(active?.enabled))
  }, [corridorForecast?.data, forecastSettings, mapReady])

  useEffect(() => {
    const map = mapRef.current
    if (!mapReady || !map || !map.isStyleLoaded()) return
    updateMarkers(map, markerRef, analysis)
    const previousFit = fittedAnalysisRef.current
    if (previousFit.map === map && previousFit.analysis === analysis) return
    if (fitRoutes(map, analysis)) fittedAnalysisRef.current = { map, analysis }
  }, [analysis, mapReady])

  return (
    <section className="map-panel" aria-label="Interactive route map">
      <div className="map-canvas" ref={mapContainer} />
      {analysis?.routes?.length > 0 && <button className="map-fit-button" type="button" onClick={handleFitRoutes} disabled={!mapReady} aria-label="Fit all route alternatives in the map"><Maximize2 size={15} /> Fit routes</button>}
      {!analysis && !isLoading && <div className="map-empty-state"><strong>Interactive route map</strong><span>Analyze a trip to draw provider-verified route geometry.</span></div>}
      {isLoading && <div className="map-loading-state"><span className="map-loader" /><strong>Fetching live routes and forecast checkpoints…</strong></div>}
      {mapError && <div className="map-error-state" role="alert"><AlertTriangle size={18} /><div><strong>Map could not load</strong><span>{mapError}</span><button type="button" onClick={retryMap}><RefreshCw size={13} /> Retry map</button></div></div>}
      <ForecastPanel key={`${corridorForecast?.status || 'idle'}-${corridorForecast?.data?.departure_time || ''}`} forecastState={corridorForecast} displayTimeZone={analysis?.displayTimeZone} onRetry={onRetryForecast} onSettings={updateForecastSettings} />
      <RiskLegend />
    </section>
  )
}
