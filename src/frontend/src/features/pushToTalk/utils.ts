const MODIFIER_KEY_CODES = new Set([
  'ControlLeft',
  'ControlRight',
  'AltLeft',
  'AltRight',
  'ShiftLeft',
  'ShiftRight',
  'MetaLeft',
  'MetaRight',
  'OSLeft',
  'OSRight',
])

const RESERVED_KEY_CODES = new Set([
  'Escape',
  'Tab',
  'Enter',
  'NumpadEnter',
  'MetaLeft',
  'MetaRight',
  'OSLeft',
  'OSRight',
])

const KEY_CODE_LABELS: Record<string, string> = {
  Space: 'Space',
  ControlLeft: 'Left Ctrl',
  ControlRight: 'Right Ctrl',
  AltLeft: 'Left Alt',
  AltRight: 'Right Alt',
  ShiftLeft: 'Left Shift',
  ShiftRight: 'Right Shift',
  CapsLock: 'Caps Lock',
  Backquote: '`',
  Minus: '-',
  Equal: '=',
  BracketLeft: '[',
  BracketRight: ']',
  Backslash: '\\',
  Semicolon: ';',
  Quote: "'",
  Comma: ',',
  Period: '.',
  Slash: '/',
  Backspace: 'Backspace',
  Delete: 'Delete',
  Insert: 'Insert',
  Home: 'Home',
  End: 'End',
  PageUp: 'Page Up',
  PageDown: 'Page Down',
}

type ElementLike = {
  nodeType?: number
  tagName?: string
  isContentEditable?: boolean
  closest?: (selector: string) => unknown
}

export type KeyboardEventLike = {
  code: string
  repeat?: boolean
  ctrlKey?: boolean
  altKey?: boolean
  metaKey?: boolean
  shiftKey?: boolean
  target: EventTarget | null
}

const asElementLike = (target: EventTarget | null): ElementLike | null => {
  if (!target || typeof target !== 'object') return null
  const candidate = target as ElementLike
  if (candidate.nodeType !== 1 || typeof candidate.tagName !== 'string') {
    return null
  }
  return candidate
}

export const isModifierKeyCode = (code: string): boolean =>
  MODIFIER_KEY_CODES.has(code)

export const isValidPushToTalkKeyCode = (code: unknown): code is string => {
  if (typeof code !== 'string') return false
  const trimmed = code.trim()
  if (!trimmed || trimmed.length > 32) return false
  return !RESERVED_KEY_CODES.has(trimmed)
}

export const formatPushToTalkKeyLabel = (code?: string): string => {
  if (!code) return ''
  if (KEY_CODE_LABELS[code]) return KEY_CODE_LABELS[code]
  if (code.startsWith('Key') && code.length === 4) return code.slice(3)
  if (code.startsWith('Digit') && code.length === 6) return code.slice(5)
  if (code.startsWith('Numpad')) return `Num ${code.slice(6)}`
  if (code.startsWith('Arrow')) return code.slice(5)
  return code
}

/**
 * Uses duck-typing instead of `instanceof HTMLElement` so elements inside a
 * Document Picture-in-Picture window (a different JS realm) are detected too.
 */
export const isEditableTarget = (target: EventTarget | null): boolean => {
  const el = asElementLike(target)
  if (!el) return false

  const tag = el.tagName?.toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
    return true
  }

  if (el.isContentEditable) {
    return true
  }

  if (
    typeof el.closest === 'function' &&
    el.closest(
      '[contenteditable="true"], [contenteditable=""], [role="textbox"], [role="searchbox"], [role="combobox"], .cm-editor'
    )
  ) {
    return true
  }

  return false
}

export const isInteractiveOverlayTarget = (
  target: EventTarget | null
): boolean => {
  const el = asElementLike(target)
  if (!el || typeof el.closest !== 'function') return false
  return Boolean(
    el.closest(
      '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], [role="menubar"]'
    )
  )
}

export const shouldTriggerPushToTalkKeyDown = (
  event: KeyboardEventLike,
  keyCode: string,
  activeElement: EventTarget | null = null
): boolean => {
  if (!keyCode || event.code !== keyCode) return false
  if (event.repeat) return false

  if (
    !isModifierKeyCode(keyCode) &&
    (event.ctrlKey || event.altKey || event.metaKey)
  ) {
    return false
  }

  if (isEditableTarget(event.target) || isEditableTarget(activeElement)) {
    return false
  }

  if (
    keyCode === 'Space' &&
    (isInteractiveOverlayTarget(event.target) ||
      isInteractiveOverlayTarget(activeElement))
  ) {
    return false
  }

  return true
}
