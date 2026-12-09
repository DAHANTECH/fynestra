import { useEffect, type RefObject } from 'react'

interface Options {
  active: boolean
  refs: Array<RefObject<HTMLElement | null>>
  onDismiss: () => void
  closeOnEscape?: boolean
}

export function useDismissableLayer({ active, refs, onDismiss, closeOnEscape = true }: Options) {
  useEffect(() => {
    if (!active) return

    function isInside(target: EventTarget | null) {
      if (!(target instanceof Node)) return false
      return refs.some(ref => ref.current?.contains(target))
    }

    function onPointerDown(event: PointerEvent) {
      if (isInside(event.target)) return
      onDismiss()
    }

    function onKeyDown(event: KeyboardEvent) {
      if (closeOnEscape && event.key === 'Escape') onDismiss()
    }

    document.addEventListener('pointerdown', onPointerDown, true)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [active, closeOnEscape, onDismiss, refs])
}
