import { RISK_META } from '../utils/formatters'

export default function RiskLegend() {
  return <div className="risk-legend" aria-label="Route risk legend">
    <span className="legend-title">Segment risk</span>
    {Object.entries(RISK_META).map(([key, item]) => <span className="legend-item" key={key}><i style={{ backgroundColor: item.color }} />{item.label}</span>)}
  </div>
}
