// "Ca să nu fie oprit sunetul": the steps prepared for the label and its distributor so the brand's posts keep
// their sound, one row per platform. Only a step the label marked done gets the positive mark; everything else
// stays neutral, because nothing has been sent and no account is on any list yet.

import { useId, useState } from 'react'
import { StatusChip } from '../ui'
import type { ClearanceItem, ClearanceView } from './commerceApi'

function Row({ item }: { item: ClearanceItem }) {
  const [open, setOpen] = useState(false)
  const detailsId = useId()
  const hasDetails = Boolean(item.what || item.caution)
  // The account; without one, the step's own words take its place (and are not repeated in the chip), unless the
  // step is done: then the chip with its mark says it.
  const chip = Boolean(item.statusLabel && (item.account || item.done))
  const who = item.account ?? (chip ? null : item.statusLabel)
  return (
    <li className="cm-clear-row">
      <div className="cm-clear-head">
        <p className="cm-clear-platform">
          {item.platformLabel && <span className="cm-clear-name">{item.platformLabel}</span>}
          {who && <span className="label cm-clear-account">{who}</span>}
        </p>
        {chip && <StatusChip tone={item.done ? 'ok' : 'idle'}>{item.statusLabel}</StatusChip>}
      </div>
      {item.title && <p className="cm-clear-title">{item.title}</p>}
      {hasDetails && (
        <>
          <button
            type="button"
            className="btn btn-quiet cm-clear-more"
            aria-expanded={open}
            aria-controls={open ? detailsId : undefined}
            onClick={() => setOpen((o) => !o)}
          >
            Detalii
          </button>
          {open && (
            <div id={detailsId} className="cm-clear-details">
              {item.what && <p>{item.what}</p>}
              {item.caution && <p className="label">{item.caution}</p>}
            </div>
          )}
        </>
      )}
    </li>
  )
}

export default function Clearance({ view }: { view: ClearanceView }) {
  const headId = useId()
  return (
    <section className="panel cm-clear" aria-labelledby={headId}>
      <h2 className="cm-clear-heading" id={headId}>
        Ca să nu fie oprit sunetul
      </h2>
      <ul className="cm-clear-list">
        {view.items.map((item) => (
          <Row key={item.key} item={item} />
        ))}
      </ul>
      {view.note && <p className="label">{view.note}</p>}
    </section>
  )
}
