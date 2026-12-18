import { ChevronLeft, ChevronRight, Layers, Pause, Play, RefreshCw, RotateCcw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { formatDateTime } from '../utils/formatters'

const MODES = [
  ['risk', 'Weather risk'],
  ['wind', 'Wind speed'],
  ['rain', 'Rainfall'],
  ['snow', 'Snowfall'],
]

function legendText(mode) {
  return {
    risk: 'Low · Moderate · High · Severe · No travel',
    wind: '<25 · 25 · 35 · 45 · 55+ mph',
    rain: '<0.10 · 0.10 · 0.25 · 0.50 · >1.00 in/hr',
    snow: '<0.5 · 0.5 · 1.0 · 2.0 · >3.0 in/hr',
  }[mode]
}

function legendScale(mode) {
  const scales = {
    risk: ['Low', 'No travel', 'linear-gradient(90deg, #16835f, #d5a31a, #df711f, #c63b3b, #7f1d1d)'],
    wind: ['Lower wind', 'Higher wind', 'linear-gradient(90deg, #0f766e, #2296a8, #d5a31a, #c63b3b, #7f1d1d)'],
    rain: ['Lighter rain', 'Heavier rain', 'linear-gradient(90deg, #d6eef6, #55a8c8, #27739c, #274b87, #4b2c75)'],
    snow: ['Lighter snow', 'Heavier snow', 'linear-gradient(90deg, #dff3f8, #8bc6dc, #4f91c0, #5966a8, #4b2c75)'],
  }
  return scales[mode]
}

export default function ForecastPanel({ forecastState, displayTimeZone, onRetry, onSettings }) {
  const forecast = forecastState.data
  const [hour, setHour] = useState(0)
  const [mode, setMode] = useState('risk')
  const [enabled, setEnabled] = useState(true)
  const [opacity, setOpacity] = useState(70)
  const [playing, setPlaying] = useState(false)
  const frame = forecast?.frames?.[hour]

  useEffect(() => {
    if (!forecast) return undefined
    onSettings({ forecastId: forecast.departure_time, hour, mode, enabled, opacity: opacity / 100 })
    return undefined
  }, [enabled, forecast, hour, mode, onSettings, opacity])

  useEffect(() => {
    if (!playing || !forecast) return undefined
    const timer = window.setInterval(() => {
      setHour((current) => {
        if (current >= 48) {
          setPlaying(false)
          return 48
        }
        return current + 1
      })
    }, 850)
    return () => window.clearInterval(timer)
  }, [forecast, playing])

  if (forecastState.status === 'loading') {
    return <section className="forecast-panel" aria-live="polite"><div className="forecast-panel-title"><Layers size={16} /><strong>Corridor forecast</strong></div><p className="forecast-status">Loading sampled 0–48 hour weather…</p></section>
  }
  if (forecastState.status === 'error') {
    return <section className="forecast-panel" aria-live="polite"><div className="forecast-panel-title"><Layers size={16} /><strong>Corridor forecast unavailable</strong></div><p className="forecast-status">{forecastState.error}</p><button className="forecast-retry" type="button" onClick={onRetry}><RefreshCw size={13} /> Retry</button></section>
  }
  if (!forecast) return null

  const unavailable = frame?.available_point_count === 0
  const sampleCount = forecast.sampling_points?.length || 0
  const [legendStart, legendEnd, legendGradient] = legendScale(mode)
  const updateHour = (value) => setHour(Math.max(0, Math.min(48, Number(value))))

  return (
    <section className="forecast-panel" aria-label="Corridor weather forecast controls">
      <div className="forecast-panel-title"><Layers size={16} /><strong>Corridor weather</strong><label className="overlay-toggle"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /> Overlay</label></div>
      <p className="forecast-context">Sampled corridor snapshot — route recommendations still use truck arrival-time weather.</p>
      <label className="forecast-mode"><span>Map mode</span><select value={mode} onChange={(event) => setMode(event.target.value)}>{MODES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <div className="forecast-time"><strong>{formatDateTime(frame?.time, displayTimeZone)}</strong><span>{unavailable ? 'Unavailable forecast hour' : `${frame?.available_point_count || 0}/${sampleCount} samples available`}</span></div>
      <div className="forecast-transport">
        <button type="button" onClick={() => updateHour(hour - 1)} disabled={hour === 0} aria-label="Previous forecast hour"><ChevronLeft size={16} /></button>
        <button type="button" onClick={() => setPlaying((value) => !value)} aria-label={playing ? 'Pause forecast animation' : 'Play forecast animation'}>{playing ? <Pause size={15} /> : <Play size={15} />}</button>
        <button type="button" onClick={() => updateHour(hour + 1)} disabled={hour === 48} aria-label="Next forecast hour"><ChevronRight size={16} /></button>
        <button className="forecast-reset" type="button" onClick={() => { setHour(0); setPlaying(false) }}><RotateCcw size={13} /> Departure</button>
      </div>
      <input className="forecast-slider" type="range" min="0" max="48" step="1" value={hour} onChange={(event) => updateHour(event.target.value)} aria-label="Forecast hour from departure" />
      <div className="forecast-ticks" aria-hidden="true"><span>0h</span><span>12h</span><span>24h</span><span>36h</span><span>48h</span></div>
      <label className="opacity-control"><span>Overlay opacity</span><input type="range" min="20" max="100" step="5" value={opacity} onChange={(event) => setOpacity(Number(event.target.value))} /></label>
      <div className="forecast-colour-scale" aria-label={`${MODES.find(([value]) => value === mode)?.[1]} intensity scale`}><span>{legendStart}</span><i style={{ background: legendGradient }} /><span>{legendEnd}</span></div>
      <p className="forecast-legend-note">{legendText(mode)}. Unavailable weather is omitted, never treated as low risk.</p>
    </section>
  )
}
