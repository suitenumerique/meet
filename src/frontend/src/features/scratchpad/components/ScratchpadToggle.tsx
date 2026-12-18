import { useTranslation } from 'react-i18next'
import { RiFileEditLine } from '@remixicon/react'
import { useSnapshot } from 'valtio'
import { css } from '@/styled-system/css'
import { ToggleButton } from '@/primitives'
import { scratchpadStore } from '@/stores/scratchpad'
import { useSidePanel } from '@/features/rooms/livekit/hooks/useSidePanel'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'

export const ScratchpadToggle = ({
  onPress,
  ...props
}: Partial<ToggleButtonProps>) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'controls.scratchpad' })
  const scratchpadSnap = useSnapshot(scratchpadStore)
  const { isScratchpadOpen, toggleScratchpad } = useSidePanel()
  const tooltipLabel = isScratchpadOpen ? 'open' : 'closed'

  return (
    <div
      className={css({
        position: 'relative',
        display: 'inline-block',
      })}
    >
      <ToggleButton
        square
        variant="primaryTextDark"
        aria-label={t(tooltipLabel)}
        tooltip={t(tooltipLabel)}
        isSelected={isScratchpadOpen}
        aria-expanded={isScratchpadOpen}
        onPress={(e) => {
          toggleScratchpad()
          onPress?.(e)
        }}
        data-attr={`controls-scratchpad-${tooltipLabel}`}
        {...props}
      >
        <RiFileEditLine />
      </ToggleButton>
      {scratchpadSnap.hasUnreadChanges && !isScratchpadOpen && (
        <div
          className={css({
            position: 'absolute',
            top: '-.25rem',
            right: '-.25rem',
            width: '1rem',
            height: '1rem',
            backgroundColor: 'alert.notification',
            borderRadius: '50%',
            zIndex: 1,
            border: '2px solid',
            borderColor: 'greyscale.250',
          })}
        />
      )}
    </div>
  )
}
