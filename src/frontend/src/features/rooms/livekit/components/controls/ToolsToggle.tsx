import { ToggleButton } from '@/primitives'
import { RiShapesLine } from '@remixicon/react'
import { useTranslation } from 'react-i18next'
import { useSidePanel } from '../../hooks/useSidePanel'
import { css } from '@/styled-system/css'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'
import { useRegisterKeyboardShortcut } from '@/features/shortcuts/useRegisterKeyboardShortcut'
import { useConfig } from '@/api/useConfig'
import { useAppParticipantCounts } from '@/features/apps/hooks/useAppParticipantCounts'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'

export const ToolsToggle = ({
  variant = 'primaryTextDark',
  onPress,
  ...props
}: ToggleButtonProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'controls.tools' })

  const { isToolsOpen, toggleTools } = useSidePanel()
  const tooltipLabel = isToolsOpen ? 'open' : 'closed'

  // A dot, as the chat's for unread messages, while others have an app open
  // that this participant is not in; the panel lists it.
  const { data } = useConfig()
  const appCounts = useAppParticipantCounts()
  const localApp = useLocalApp()
  const hasAppToJoin = !!data?.apps?.some(
    (app) => appCounts.has(app.id) && app.id !== localApp?.id
  )

  useRegisterKeyboardShortcut({
    id: 'recording',
    handler: toggleTools,
  })

  return (
    <div
      className={css({
        position: 'relative',
        display: 'inline-block',
      })}
    >
      <ToggleButton
        square
        variant={variant}
        aria-label={t(tooltipLabel)}
        tooltip={t(tooltipLabel)}
        isSelected={isToolsOpen}
        aria-expanded={isToolsOpen}
        onPress={(e) => {
          toggleTools()
          onPress?.(e)
        }}
        {...props}
        data-attr="toggle-tools"
      >
        <RiShapesLine />
      </ToggleButton>
      {hasAppToJoin && (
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
