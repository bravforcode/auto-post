/** Tiny toast system — bottom-right stack, auto-dismiss 4s, aria-live polite.
 *  Context defaults to a no-op so components stay safe without a provider. */
import { createContext, useCallback, useContext, useRef, useState } from 'react'
import type { ReactNode } from 'react'

type ToastKind = 'success' | 'error'

interface ToastItem {
  id: number
  kind: ToastKind
  msg: string
}

type PushToast = (kind: ToastKind, msg: string) => void

const ToastCtx = createContext<PushToast>(() => {})

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const seq = useRef(0)

  const push = useCallback<PushToast>((kind, msg) => {
    const id = ++seq.current
    setToasts((ts) => [...ts, { id, kind, msg }])
    setTimeout(() => setToasts((ts) => ts.filter((t) => t.id !== id)), 4000)
  }, [])

  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[100] flex flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            data-testid={`toast-${t.kind}`}
            role="status"
            className={`rounded-lg px-4 py-2 text-sm font-medium text-white shadow-lg ${
              t.kind === 'success' ? 'bg-green-600' : 'bg-red-600'
            }`}
          >
            {t.msg}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

export function useToast(): PushToast {
  return useContext(ToastCtx)
}
