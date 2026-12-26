import type { RowFlag } from '../types'

interface Props {
  flag?: RowFlag
}

const LABELS: Record<string, string> = {
  clear: 'Clear',
  math_mismatch: 'Math error',
  vague_lump_sum: 'Vague lump sum',
  missing_spec_or_brand: 'Missing spec/brand',
  possible_overlap_double_bill: 'Possible overlap',
  cannot_judge: 'Cannot judge',
  check_negative: 'Check negative',
  package_scope: 'Package inclusions',
  service_scope: 'Check fee',
  parts_scope: 'Visit and labour',
  unit_basis: 'Check units',
  separate_charge: 'Check exclusions',
  room_days: 'Room days',
  itemisation: 'Request breakdown',
  freight_basis: 'Freight calculation',
  free_days: 'Check free days',
  duty_proof: 'Duty receipt',
  origin_fees: 'Origin charges',
  uncertain: 'Uncertain',
  unreadable: 'Unreadable',
  abstain: 'Abstained',
}

export function FlagBadge({ flag }: Props) {
  if (!flag) {
    return <span className="badge grey">Not audited</span>
  }
  const text = LABELS[flag.label] ?? flag.label.replace(/_/g, ' ')
  const pct =
    flag.label === 'cannot_judge' && flag.evaluable_confidence !== null
      ? `${Math.round(flag.evaluable_confidence * 100)}% spec`
      : flag.confidence !== null
        ? `${Math.round(flag.confidence * 100)}%`
        : null

  const probBreakdown = Object.entries(flag.probs || {})
    .map(([k, v]) => `${k}: ${Math.round(v * 100)}%`)
    .join(', ')

  const title = [flag.message, probBreakdown ? `Prism probs: ${probBreakdown}` : '', `Source: ${flag.source}`]
    .filter(Boolean)
    .join('\n')

  return (
    <span className={`badge ${flag.severity}`} title={title}>
      <span>{text}</span>
      {pct && <span style={{ fontFamily: 'var(--mono)' }}>{pct}</span>}
    </span>
  )
}
