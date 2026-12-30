interface PlanProgressProps {
  done: number
  total: number
  label: string
}

export function PlanProgress({ done, total, label }: PlanProgressProps) {
  const percent = total > 0 ? Math.min(100, Math.round((100 * done) / total)) : 0

  return (
    <div
      aria-label={label}
      aria-valuenow={percent}
      className="relative grid size-16 shrink-0 place-items-center text-primary"
      role="progressbar"
    >
      <svg aria-hidden className="absolute inset-0 -rotate-90" fill="none" viewBox="0 0 64 64">
        <circle cx="32" cy="32" r="28" stroke="currentColor" strokeOpacity=".12" strokeWidth="5" />
        {percent > 0 && (
          <circle
            cx="32"
            cy="32"
            pathLength="100"
            r="28"
            stroke="currentColor"
            strokeDasharray={percent + ' 100'}
            strokeLinecap="round"
            strokeWidth="5"
          />
        )}
      </svg>
      <span className="text-sm font-semibold tabular-nums">{percent}%</span>
    </div>
  )
}
