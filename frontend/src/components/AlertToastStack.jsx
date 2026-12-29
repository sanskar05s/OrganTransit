export function AlertToastStack({ alerts, onDismiss }) {
  if (!alerts?.length) return null
  return (
    <aside className="alert-toast-stack" aria-label="New alerts" aria-live="polite" aria-relevant="additions">
      {alerts.slice(-3).map((alert) => (
        <div className="alert-toast" key={alert.id}>
          <div>
            <strong>New alert</strong>
            <p>{alert.message}</p>
          </div>
          <button type="button" onClick={() => onDismiss(alert.id)} aria-label="Dismiss alert">Dismiss</button>
        </div>
      ))}
    </aside>
  )
}
