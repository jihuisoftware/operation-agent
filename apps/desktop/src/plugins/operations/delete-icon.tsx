import { Button, Codicon, Tip, cn } from '@hermes/plugin-sdk'
interface Props {
  label: string
  onClick: () => void
  disabled?: boolean
  busy?: boolean
  overlay?: boolean
}
export function DeleteIcon({ label, onClick, disabled, busy, overlay }: Props) {
  return (
    <Tip label={label}>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        aria-label={label}
        disabled={disabled}
        loading={busy}
        onClick={onClick}
        className={cn(
          'rounded-full text-foreground/60 transition-colors hover:bg-destructive/10 hover:text-destructive focus-visible:bg-destructive/10 focus-visible:text-destructive motion-reduce:transition-none',
          overlay &&
            'absolute right-2 top-2 bg-background/70 text-foreground/80 shadow-sm ring-1 ring-black/5 backdrop-blur-md hover:bg-background focus-visible:bg-background'
        )}
      >
        <Codicon aria-hidden name="trash" size="1rem" />
      </Button>
    </Tip>
  )
}
