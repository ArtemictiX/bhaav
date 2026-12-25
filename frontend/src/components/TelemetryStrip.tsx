import type { TelemetryEvent } from '../types'

interface Props {
  events: TelemetryEvent[]
}

export function TelemetryStrip({ events }: Props) {
  const totalMs = events.reduce((acc, e) => acc + (e.ms || 0), 0)

  return (
    <div className="telemetry-bar">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <strong>Sarvam Engine Telemetry</strong>
        <div className="telemetry-meta">
          <span>{events.length} events</span>
          <span>{totalMs} ms</span>
          <span>Estimated costs where available</span>
        </div>
      </div>
      {events.length > 0 && (
        <div className="telemetry-pills">
          {events.map((e, i) => (
            <span key={i} className="telemetry-pill" title={e.note ?? ''}>
              <strong>{e.product}</strong>
              <span>({e.model})</span>
              <span>{e.ms}ms</span>
              <span>{e.est_cost_inr == null ? 'cost unknown' : `₹${e.est_cost_inr.toFixed(5)}`}</span>
              <span className={`badge ${e.source === 'live' ? 'green' : e.source === 'abstain' ? 'amber' : 'grey'}`}>
                {e.source}
              </span>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
