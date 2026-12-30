import { describe, expect, it } from 'vitest'
import {
  formatPushToTalkKeyLabel,
  isEditableTarget,
  isModifierKeyCode,
  isValidPushToTalkKeyCode,
  shouldTriggerPushToTalkKeyDown,
} from './utils'

const createMockElement = (
  tagName: string,
  options: {
    isContentEditable?: boolean
    closestSelectorMatches?: string[]
  } = {}
) =>
  ({
    nodeType: 1,
    tagName,
    isContentEditable: options.isContentEditable ?? false,
    closest: (selector: string) =>
      options.closestSelectorMatches?.some((match) => selector.includes(match))
        ? {}
        : null,
  }) as unknown as EventTarget

describe('pushToTalk utils', () => {
  it('formats common KeyboardEvent.code values into readable labels', () => {
    expect(formatPushToTalkKeyLabel('Space')).toBe('Space')
    expect(formatPushToTalkKeyLabel('KeyV')).toBe('V')
    expect(formatPushToTalkKeyLabel('Digit4')).toBe('4')
    expect(formatPushToTalkKeyLabel('ControlRight')).toBe('Right Ctrl')
    expect(formatPushToTalkKeyLabel('AltLeft')).toBe('Left Alt')
    expect(formatPushToTalkKeyLabel('CapsLock')).toBe('Caps Lock')
    expect(formatPushToTalkKeyLabel('Backquote')).toBe('`')
    expect(formatPushToTalkKeyLabel('Numpad0')).toBe('Num 0')
    expect(formatPushToTalkKeyLabel('F8')).toBe('F8')
    expect(formatPushToTalkKeyLabel('')).toBe('')
  })

  it('validates allowed vs reserved key codes', () => {
    expect(isValidPushToTalkKeyCode('Space')).toBe(true)
    expect(isValidPushToTalkKeyCode('KeyV')).toBe(true)
    expect(isValidPushToTalkKeyCode('ControlRight')).toBe(true)
    expect(isValidPushToTalkKeyCode('Backquote')).toBe(true)

    expect(isValidPushToTalkKeyCode('Escape')).toBe(false)
    expect(isValidPushToTalkKeyCode('Tab')).toBe(false)
    expect(isValidPushToTalkKeyCode('Enter')).toBe(false)
    expect(isValidPushToTalkKeyCode('MetaLeft')).toBe(false)
    expect(isValidPushToTalkKeyCode('')).toBe(false)
    expect(isValidPushToTalkKeyCode(null)).toBe(false)
  })

  it('identifies modifier key codes accurately', () => {
    expect(isModifierKeyCode('ControlRight')).toBe(true)
    expect(isModifierKeyCode('AltLeft')).toBe(true)
    expect(isModifierKeyCode('ShiftRight')).toBe(true)
    expect(isModifierKeyCode('Space')).toBe(false)
    expect(isModifierKeyCode('KeyV')).toBe(false)
  })

  it('detects editable targets including inputs, contenteditable, and CodeMirror', () => {
    expect(isEditableTarget(createMockElement('INPUT'))).toBe(true)
    expect(isEditableTarget(createMockElement('TEXTAREA'))).toBe(true)
    expect(isEditableTarget(createMockElement('SELECT'))).toBe(true)
    expect(
      isEditableTarget(createMockElement('DIV', { isContentEditable: true }))
    ).toBe(true)
    expect(
      isEditableTarget(
        createMockElement('DIV', { closestSelectorMatches: ['.cm-editor'] })
      )
    ).toBe(true)
    expect(
      isEditableTarget(
        createMockElement('DIV', {
          closestSelectorMatches: ['[role="textbox"]'],
        })
      )
    ).toBe(true)
    expect(isEditableTarget(createMockElement('BUTTON'))).toBe(false)
    expect(isEditableTarget(null)).toBe(false)
  })

  it('decides when keydown should trigger push-to-talk', () => {
    const bodyEl = createMockElement('BODY')
    const buttonEl = createMockElement('BUTTON')
    const inputEl = createMockElement('INPUT')
    const dialogButtonEl = createMockElement('BUTTON', {
      closestSelectorMatches: ['[role="dialog"]'],
    })

    // Normal Space press on main canvas or toolbar button triggers
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'Space', target: bodyEl },
        'Space',
        buttonEl
      )
    ).toBe(true)

    // Key repeat is ignored
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'Space', repeat: true, target: bodyEl },
        'Space'
      )
    ).toBe(false)

    // Ctrl+V does not trigger KeyV push-to-talk
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'KeyV', ctrlKey: true, target: bodyEl },
        'KeyV'
      )
    ).toBe(false)

    // Dedicated modifier key binding (Right Ctrl) works even though ctrlKey is true
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'ControlRight', ctrlKey: true, target: bodyEl },
        'ControlRight'
      )
    ).toBe(true)

    // Typing inside an input never triggers PTT
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'Space', target: inputEl },
        'Space'
      )
    ).toBe(false)

    // Space inside a dialog does not hijack dialog controls
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'Space', target: dialogButtonEl },
        'Space'
      )
    ).toBe(false)

    // Non-Space custom key still works when a non-editable element in a dialog is focused
    expect(
      shouldTriggerPushToTalkKeyDown(
        { code: 'ControlRight', ctrlKey: true, target: dialogButtonEl },
        'ControlRight'
      )
    ).toBe(true)
  })
})
