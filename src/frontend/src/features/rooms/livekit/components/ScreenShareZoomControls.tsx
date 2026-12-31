import { css } from '@/styled-system/css'
import { Button, Icon } from '@/primitives'
import { RiFullscreenExitLine } from '@remixicon/react'
import { useTranslation } from 'react-i18next'
import { Toolbar } from 'react-aria-components'
import { useEffect, useRef } from 'react'
import { isMacintosh } from '@/utils/livekit'
import { srOnly } from '@/styles/a11y'
import { ScreenShareFullscreenButton } from './ScreenShareFullscreenButton'

interface ScreenShareZoomControlsProps {
  containerRef: React.RefObject<HTMLDivElement | null>
  isZoomed: boolean
  zoomPercentage: number
  canZoomIn: boolean
  canZoomOut: boolean
  onZoomIn: () => void
  onZoomOut: () => void
  onResetZoom: () => void
}

export const ScreenShareZoomControls = ({
  containerRef,
  isZoomed,
  zoomPercentage,
  canZoomIn,
  canZoomOut,
  onZoomIn,
  onZoomOut,
  onResetZoom,
}: ScreenShareZoomControlsProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'screenShareZoom' })

  const zoomInButtonRef = useRef<HTMLButtonElement>(null)
  const hadFocusInCollapsibleRef = useRef(false)

  // Back at 100 % the collapsible controls are disabled and hidden, which drops
  // keyboard focus on the body. Hand it to the zoom in button instead, the only
  // control of that group still reachable.
  useEffect(() => {
    if (isZoomed || !hadFocusInCollapsibleRef.current) return
    hadFocusInCollapsibleRef.current = false
    zoomInButtonRef.current?.focus()
  }, [isZoomed])

  const wheelShortcut = t(isMacintosh() ? 'wheelShortcutMac' : 'wheelShortcut')

  return (
    <div
      data-theme="dark"
      className={css({
        position: 'absolute',
        bottom: '12px',
        // centered under the shared screen, whatever its width when it opens
        left: '50%',
        transform: 'translateX(-50%)',
        zIndex: 2,
        pointerEvents: 'auto',
      })}
    >
      <Toolbar
        aria-label={t('toolbarLabel')}
        className={css({
          display: 'flex',
          alignItems: 'center',
          gap: '0.25rem',
          backgroundColor: 'background.surface.tertiary',
          borderRadius: '4px',
          padding: '0.25rem',
          opacity: 0.7,
          transition: 'opacity 200ms linear',
          _hover: {
            opacity: 0.95,
          },
        })}
      >
        <span className={srOnly}>
          {t(isMacintosh() ? 'wheelShortcutHintMac' : 'wheelShortcutHint')}
        </span>
        {/* Animated wrapper: collapses to 0 when not zoomed. padding/margin
            trick keeps overflow:hidden from clipping focus rings. */}
        <div
          className={css({
            display: 'flex',
            alignItems: 'center',
            gap: '0.25rem',
            overflow: 'hidden',
            transition:
              'max-width 200ms ease-out, opacity 200ms ease-out, margin-right 200ms ease-out',
            padding: '3px',
            margin: '-3px',
          })}
          style={{
            maxWidth: isZoomed ? '12rem' : '0',
            opacity: isZoomed ? 1 : 0,
            // Collapsed, it still counts for the gap of the toolbar, which
            // left more room before the zoom in button than around it.
            marginRight: isZoomed ? undefined : 'calc(-3px - 0.25rem)',
          }}
          aria-hidden={!isZoomed}
          onFocus={() => {
            hadFocusInCollapsibleRef.current = true
          }}
          onBlur={(e) => {
            // Disabling a focused button blurs it with no relatedTarget, so the
            // flag must survive that case for the effect above to rescue focus.
            if (e.relatedTarget) hadFocusInCollapsibleRef.current = false
          }}
        >
          <Button
            size="sm"
            variant="primaryTextDark"
            square
            tooltip={t('fitToWindow')}
            aria-label={t('fitToWindow')}
            isDisabled={!isZoomed}
            onPress={onResetZoom}
          >
            <RiFullscreenExitLine size={20} />
          </Button>
          <Button
            size="sm"
            variant="primaryTextDark"
            square
            tooltip={t('zoomOutWithShortcut', {
              shortcut: wheelShortcut,
            })}
            aria-label={t('zoomOut')}
            isDisabled={!isZoomed || !canZoomOut}
            onPress={onZoomOut}
          >
            <Icon name="zoom-minus" size={20} />
          </Button>
          {/* Visual only - zoom level is announced via useScreenReaderAnnounce. */}
          <span
            aria-hidden="true"
            className={css({
              color: 'content.semantic.neutral.primary',
              fontSize: 'sm',
              fontWeight: 'medium',
              minWidth: '3.25rem',
              textAlign: 'center',
              userSelect: 'none',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 0.25rem',
              whiteSpace: 'nowrap',
            })}
          >
            {zoomPercentage} %
          </span>
        </div>
        <Button
          ref={zoomInButtonRef}
          size="sm"
          variant="primaryTextDark"
          square
          tooltip={t('zoomInWithShortcut', { shortcut: wheelShortcut })}
          aria-label={t('zoomIn')}
          isDisabled={!canZoomIn}
          onPress={onZoomIn}
        >
          <Icon name="zoom-plus" size={20} />
        </Button>
        <ScreenShareFullscreenButton containerRef={containerRef} />
      </Toolbar>
    </div>
  )
}
