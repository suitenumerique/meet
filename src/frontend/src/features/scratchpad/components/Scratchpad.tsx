import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { Compartment, EditorState } from '@codemirror/state'
import {
  drawSelection,
  dropCursor,
  EditorView,
  highlightActiveLine,
  keymap,
  placeholder as cmPlaceholder,
} from '@codemirror/view'
import { defaultKeymap, indentWithTab } from '@codemirror/commands'
import { markdown } from '@codemirror/lang-markdown'
import { defaultHighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { yCollab, yUndoManagerKeymap } from 'y-codemirror.next'
import { RiCheckLine, RiDownloadLine, RiFileCopyLine } from '@remixicon/react'
import { css } from '@/styled-system/css'
import { styled } from '@/styled-system/jsx'
import { Button, Text } from '@/primitives'
import { scratchpadStore } from '@/stores/scratchpad'

const ScratchpadContainer = styled('div', {
  base: {
    display: 'flex',
    padding: '0 1.5rem 1.25rem',
    flexGrow: 1,
    flexDirection: 'column',
    minHeight: 0,
    gap: '0.625rem',
  },
})

const DisclaimerBox = styled('div', {
  base: {
    display: 'flex',
    padding: '0.625rem 0.75rem',
    backgroundColor: 'greyscale.50',
    borderRadius: 4,
  },
})

const ToolbarRow = styled('div', {
  base: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '0.5rem',
    flexWrap: 'wrap',
  },
})

const CollaboratorsRow = styled('div', {
  base: {
    display: 'flex',
    alignItems: 'center',
    gap: '0.375rem',
    flexWrap: 'wrap',
    minHeight: '1.5rem',
  },
})

const ActionsRow = styled('div', {
  base: {
    display: 'flex',
    alignItems: 'center',
    gap: '0.25rem',
    marginLeft: 'auto',
  },
})

const EditorHost = styled('div', {
  base: {
    flexGrow: 1,
    minHeight: 0,
    display: 'flex',
    flexDirection: 'column',
    borderWidth: '1px',
    borderStyle: 'solid',
    borderColor: 'greyscale.200',
    borderRadius: 6,
    backgroundColor: 'white',
    overflow: 'hidden',
    '&:focus-within': {
      borderColor: 'primary.600',
      outline: '2px solid',
      outlineColor: 'primary.100',
    },
  },
})

const scratchpadEditorTheme = EditorView.theme({
  '&': {
    height: '100%',
    fontSize: '0.875rem',
    fontFamily: 'inherit',
    color: 'inherit',
    backgroundColor: 'transparent',
  },
  '&.cm-focused': {
    outline: 'none',
  },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: 'inherit',
    lineHeight: '1.6',
  },
  '.cm-content': {
    padding: '1.35rem 0.875rem 2rem',
    minHeight: '100%',
    caretColor: 'currentColor',
  },
  '.cm-line': {
    padding: '0 2px',
  },
  '.cm-activeLine': {
    backgroundColor: 'rgba(0, 0, 0, 0.025)',
  },
  '.cm-placeholder': {
    color: '#6b7280',
    fontStyle: 'normal',
  },
  // Override y-codemirror.next remote cursor styles so participant name pills
  // are crisp, readable, and always visible while collaborators are editing.
  '.cm-ySelectionCaret': {
    position: 'relative',
    borderLeftWidth: '2px',
    borderLeftStyle: 'solid',
    borderRight: 'none',
    marginLeft: '-1px',
    marginRight: '-1px',
    boxSizing: 'border-box',
    display: 'inline',
  },
  '.cm-ySelectionCaretDot': {
    display: 'none',
  },
  '.cm-ySelectionInfo': {
    position: 'absolute',
    top: '-1.35em',
    left: '-2px',
    fontSize: '0.6875rem',
    fontFamily: 'system-ui, -apple-system, sans-serif',
    fontStyle: 'normal',
    fontWeight: '600',
    lineHeight: '1.25',
    userSelect: 'none',
    pointerEvents: 'none',
    color: '#ffffff',
    padding: '1px 5px',
    borderRadius: '3px 3px 3px 0',
    zIndex: 101,
    opacity: 1,
    whiteSpace: 'nowrap',
    boxShadow: '0 1px 2px rgba(0, 0, 0, 0.2)',
  },
  '.cm-ySelectionCaret:hover > .cm-ySelectionInfo': {
    opacity: 1,
    zIndex: 102,
  },
})

export const Scratchpad = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'scratchpad' })
  const snap = useSnapshot(scratchpadStore)

  const hostRef = useRef<HTMLDivElement>(null)
  const viewRef = useRef<EditorView | null>(null)
  const readOnlyCompartmentRef = useRef(new Compartment())
  const [copied, setCopied] = useState(false)
  const copiedTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const yText = scratchpadStore.yText
  const awareness = scratchpadStore.awareness
  const undoManager = scratchpadStore.undoManager
  const provider = scratchpadStore.provider
  const isReadOnly = snap.isReadOnly

  const placeholderText = isReadOnly
    ? t('readOnlyPlaceholder')
    : t('placeholder')

  useEffect(() => {
    const container = hostRef.current
    if (!container || !yText || !awareness || !undoManager) return

    const readOnlyCompartment = readOnlyCompartmentRef.current

    const state = EditorState.create({
      doc: yText.toString(),
      extensions: [
        EditorView.lineWrapping,
        drawSelection(),
        dropCursor(),
        highlightActiveLine(),
        markdown(),
        syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
        cmPlaceholder(placeholderText),
        EditorView.contentAttributes.of({
          'aria-label': t('editorLabel'),
        }),
        readOnlyCompartment.of([
          EditorState.readOnly.of(isReadOnly),
          EditorView.editable.of(!isReadOnly),
        ]),
        keymap.of([...yUndoManagerKeymap, ...defaultKeymap, indentWithTab]),
        yCollab(yText, awareness, { undoManager }),
        scratchpadEditorTheme,
      ],
    })

    const view = new EditorView({
      state,
      parent: container,
    })
    viewRef.current = view

    const raf = requestAnimationFrame(() => {
      if (!isReadOnly) {
        view.focus()
      }
    })

    return () => {
      cancelAnimationFrame(raf)
      provider?.clearLocalCursor()
      view.destroy()
      viewRef.current = null
    }
    // Re-create EditorView only if the underlying Yjs session objects change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [yText, awareness, undoManager, provider])

  // Dynamically toggle read-only mode if participant permissions change mid-call.
  useEffect(() => {
    const view = viewRef.current
    if (!view) return
    view.dispatch({
      effects: readOnlyCompartmentRef.current.reconfigure([
        EditorState.readOnly.of(isReadOnly),
        EditorView.editable.of(!isReadOnly),
      ]),
    })
  }, [isReadOnly])

  useEffect(() => {
    return () => {
      if (copiedTimeoutRef.current) {
        clearTimeout(copiedTimeoutRef.current)
      }
    }
  }, [])

  const handleCopy = useCallback(async () => {
    const text = scratchpadStore.yText?.toString() ?? ''
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      if (copiedTimeoutRef.current) {
        clearTimeout(copiedTimeoutRef.current)
      }
      copiedTimeoutRef.current = setTimeout(() => setCopied(false), 2000)
    } catch (error) {
      console.warn('[Scratchpad] Failed to copy to clipboard:', error)
    }
  }, [])

  const handleDownload = useCallback(() => {
    const text = scratchpadStore.yText?.toString() ?? ''
    const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `meeting-notes-${new Date().toISOString().slice(0, 10)}.md`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }, [])

  // Prevent room keyboard shortcuts and Space push-to-talk while typing,
  // while still letting Escape close the side panel.
  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Escape') {
      e.stopPropagation()
    }
  }

  const handleKeyUp = (e: React.KeyboardEvent<HTMLDivElement>) => {
    e.stopPropagation()
  }

  const activeCollaborators = snap.collaborators.filter(
    (c) => c.hasActiveCursor || c.isLocal
  )

  return (
    <ScratchpadContainer>
      <DisclaimerBox>
        <Text variant="sm">
          {isReadOnly ? t('readOnlyDisclaimer') : t('disclaimer')}
        </Text>
      </DisclaimerBox>

      <ToolbarRow>
        <CollaboratorsRow aria-label={t('collaboratorsLabel')}>
          {activeCollaborators.map((collaborator) => (
            <span
              key={collaborator.identity}
              className={css({
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.3rem',
                fontSize: '0.75rem',
                padding: '0.125rem 0.5rem',
                borderRadius: '9999px',
                backgroundColor: 'greyscale.50',
                borderWidth: '1px',
                borderStyle: 'solid',
                borderColor: 'greyscale.200',
                maxWidth: '9.5rem',
              })}
              title={collaborator.name}
            >
              <span
                className={css({
                  width: '0.5rem',
                  height: '0.5rem',
                  borderRadius: '50%',
                  flexShrink: 0,
                })}
                style={{ backgroundColor: collaborator.color }}
                aria-hidden="true"
              />
              <span
                className={css({
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                })}
              >
                {collaborator.isLocal
                  ? t('youLabel', { name: collaborator.name })
                  : collaborator.name}
              </span>
            </span>
          ))}
        </CollaboratorsRow>

        <ActionsRow>
          <Button
            square
            size="xs"
            variant="tertiaryText"
            onPress={() => void handleCopy()}
            aria-label={copied ? t('copied') : t('copy')}
            tooltip={copied ? t('copied') : t('copy')}
          >
            {copied ? <RiCheckLine size={16} /> : <RiFileCopyLine size={16} />}
          </Button>
          <Button
            square
            size="xs"
            variant="tertiaryText"
            onPress={handleDownload}
            aria-label={t('download')}
            tooltip={t('download')}
          >
            <RiDownloadLine size={16} />
          </Button>
        </ActionsRow>
      </ToolbarRow>

      <EditorHost
        ref={hostRef}
        onKeyDown={handleKeyDown}
        onKeyUp={handleKeyUp}
      />
    </ScratchpadContainer>
  )
}
