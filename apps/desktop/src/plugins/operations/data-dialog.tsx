import {
  Button,
  Codicon,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger
} from '@hermes/plugin-sdk'
import { type ReactNode, useState } from 'react'

interface DataDialogProps {
  label: string
  title?: string
  description?: string
  icon?: string
  children: ReactNode | ((close: () => void) => ReactNode)
}

export function DataDialog({ label, title, description, icon, children }: DataDialogProps) {
  const [open, setOpen] = useState(false)

  return (
    <Dialog onOpenChange={setOpen} open={open}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">
          {icon && <Codicon name={icon} />}
          {label}
        </Button>
      </DialogTrigger>
      {open && (
        <DialogContent
          aria-describedby={undefined}
          bodyClassName="@container max-h-[85vh] space-y-5 overflow-auto p-5 text-sm [overflow-wrap:anywhere]"
          className="w-[94vw] max-w-2xl"
        >
          <DialogHeader>
            <DialogTitle>{title || label}</DialogTitle>
            {description && <DialogDescription>{description}</DialogDescription>}
          </DialogHeader>
          {typeof children === 'function' ? children(() => setOpen(false)) : children}
        </DialogContent>
      )}
    </Dialog>
  )
}

interface Revision {
  at: string
  actor: string
  reason: string
  markdown: string
}

export function ReportVersions({ items }: { items?: Revision[] }) {
  if (!items?.length) {
    return null
  }

  return (
    <DataDialog icon="history" label="修改记录">
      {items.map(item => (
        <article className="space-y-2 border-b pb-4 last:border-0" key={item.at}>
          <p className="text-xs text-muted-foreground">
            {new Date(item.at).toLocaleString('zh-CN')} · {item.actor}
          </p>
          <h3 className="font-medium">{item.reason}</h3>
          <p className="whitespace-pre-wrap">{item.markdown}</p>
        </article>
      ))}
    </DataDialog>
  )
}
