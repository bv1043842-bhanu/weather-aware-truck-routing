import { ArrowDownUp, CalendarClock, RotateCcw, Search, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { nextFutureHour } from '../utils/formatters'

const exampleTrip = {
  origin: 'Chicago, Illinois, USA',
  destination: 'New York, New York, USA',
  loadWeight: '35000',
  interval: '25',
}

function initialForm() {
  return { ...exampleTrip, ...nextFutureHour() }
}

export default function TripForm({ onAnalyze, onResetResults, onCancel, isLoading }) {
  const [form, setForm] = useState(initialForm)
  const [error, setError] = useState('')
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'your local timezone'

  const update = (field) => (event) => setForm((current) => ({ ...current, [field]: event.target.value }))

  const swapLocations = () => setForm((current) => ({
    ...current,
    origin: current.destination,
    destination: current.origin,
  }))

  const loadExample = () => {
    setForm(initialForm())
    setError('')
  }

  const reset = () => {
    setForm(initialForm())
    setError('')
    onResetResults()
  }

  const submit = (event) => {
    event.preventDefault()
    if (!form.origin.trim() || !form.destination.trim()) {
      setError('Enter both an origin and destination.')
      return
    }
    if (!form.date || !form.time) {
      setError('Choose a future departure date and time.')
      return
    }
    const departure = new Date(`${form.date}T${form.time}`)
    if (Number.isNaN(departure.getTime()) || departure <= new Date()) {
      setError('Departure must be a future local time.')
      return
    }
    const loadWeight = Number(form.loadWeight)
    if (!Number.isFinite(loadWeight) || loadWeight <= 0 || loadWeight > 200000) {
      setError('Load weight must be between 1 and 200,000 lbs.')
      return
    }
    setError('')
    onAnalyze({
      origin: form.origin.trim(),
      destination: form.destination.trim(),
      departure_time: departure.toISOString(),
      load_weight_lbs: loadWeight,
      interval_miles: Number(form.interval),
      displayTimeZone: timezone,
    })
  }

  return (
    <section className="planner-section" aria-labelledby="trip-heading">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Trip configuration</p>
          <h1 id="trip-heading">Plan a route</h1>
        </div>
        <button className="text-button" type="button" onClick={loadExample} disabled={isLoading}>
          <Sparkles size={14} aria-hidden="true" /> Example
        </button>
      </div>

      <form className="trip-form" onSubmit={submit} noValidate>
        <label>
          <span>Origin city</span>
          <input value={form.origin} onChange={update('origin')} placeholder="City, state, country" autoComplete="shipping address-level2" disabled={isLoading} />
        </label>
        <div className="swap-row">
          <span aria-hidden="true" />
          <button className="icon-button" type="button" onClick={swapLocations} aria-label="Swap origin and destination" disabled={isLoading}>
            <ArrowDownUp size={16} />
          </button>
        </div>
        <label>
          <span>Destination city</span>
          <input value={form.destination} onChange={update('destination')} placeholder="City, state, country" autoComplete="shipping address-level2" disabled={isLoading} />
        </label>

        <div className="field-grid">
          <label>
            <span>Departure date</span>
            <input type="date" value={form.date} onChange={update('date')} disabled={isLoading} />
          </label>
          <label>
            <span>Departure time</span>
            <input type="time" value={form.time} onChange={update('time')} disabled={isLoading} />
          </label>
        </div>
        <p className="timezone-note"><CalendarClock size={14} aria-hidden="true" /> Entered in <strong>{timezone}</strong>; sent to the API with a UTC offset.</p>

        <div className="field-grid">
          <label>
            <span>Load weight (lbs)</span>
            <input type="number" min="1" max="200000" step="1" value={form.loadWeight} onChange={update('loadWeight')} disabled={isLoading} />
          </label>
          <label>
            <span>Sampling interval</span>
            <select value={form.interval} onChange={update('interval')} disabled={isLoading}>
              <option value="10">10 miles</option>
              <option value="25">25 miles</option>
              <option value="50">50 miles</option>
            </select>
          </label>
        </div>

        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="primary-button" type="submit" disabled={isLoading}>
          <Search size={17} aria-hidden="true" />
          {isLoading ? 'Analyzing live route data…' : 'Analyze routes'}
        </button>
        {isLoading ? (
          <button className="reset-button" type="button" onClick={onCancel}>
            <RotateCcw size={14} aria-hidden="true" /> Cancel analysis
          </button>
        ) : (
          <button className="reset-button" type="button" onClick={reset}>
            <RotateCcw size={14} aria-hidden="true" /> Reset planner
          </button>
        )}
      </form>
    </section>
  )
}
