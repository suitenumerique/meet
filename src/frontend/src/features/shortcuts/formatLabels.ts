import type { Shortcut } from './types'
import { isMacintosh } from '@/utils/livekit'
import { formatPushToTalkKeyLabel } from '@/features/pushToTalk/utils'

// Visible label for a shortcut (uses ⌘/Ctrl prefix when needed).
export const formatShortcutLabel = (shortcut?: Shortcut) => {
  if (!shortcut) return '—'
  const key = shortcut.key?.toUpperCase()
  if (!key) return '—'
  const parts: string[] = []
  if (shortcut.ctrlKey) parts.push(isMacintosh() ? '⌘' : 'Ctrl')
  if (shortcut.altKey) parts.push(isMacintosh() ? '⌥' : 'Alt')
  if (shortcut.shiftKey) parts.push('Shift')
  parts.push(key)
  return parts.join('+')
}

// SR-friendly label for a shortcut (reads "Control plus D").
export const formatShortcutLabelForSR = (
  shortcut: Shortcut | undefined,
  {
    controlLabel,
    commandLabel,
    altLabel,
    optionLabel,
    shiftLabel,
    plusLabel,
    noShortcutLabel,
    keyLabels,
  }: {
    controlLabel: string
    commandLabel: string
    altLabel: string
    optionLabel: string
    shiftLabel: string
    plusLabel: string
    noShortcutLabel: string
    // Spelled-out names for keys screen readers may skip or mispronounce.
    keyLabels?: Record<string, string>
  }
) => {
  if (!shortcut) return noShortcutLabel
  const key = keyLabels?.[shortcut.key] ?? shortcut.key?.toUpperCase()
  if (!key) return noShortcutLabel
  const ctrlWord = isMacintosh() ? commandLabel : controlLabel
  const altWord = isMacintosh() ? optionLabel : altLabel
  const parts: string[] = []
  if (shortcut.ctrlKey) parts.push(ctrlWord)
  if (shortcut.altKey) parts.push(altWord)
  if (shortcut.shiftKey) parts.push(shiftLabel)
  parts.push(key)
  return parts.join(` ${plusLabel} `)
}

// Extract displayable key name from KeyboardEvent.code (ex: KeyV -> V, Space -> Space).
export const getKeyLabelFromCode = (code?: string) =>
  formatPushToTalkKeyLabel(code)
