import { useToast } from 'react-aria'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { RiCloseLine } from '@remixicon/react'
import { HStack } from '@/styled-system/jsx'
import { css } from '@/styled-system/css'
import { Button, Div } from '@/primitives'
import { reportError } from '@/features/analytics/telemetry'
import { useAppsApi } from '@/features/apps/api/useAppsApi'
import { type ToastProps } from './Toast'
import { StyledToastContainer } from './StyledToastContainer'

export function ToastAppOpened({ state, ...props }: Readonly<ToastProps>) {
  const { t } = useTranslation('notifications')
  const ref = useRef(null)
  const { toastProps, contentProps, titleProps, closeButtonProps } = useToast(
    props,
    state,
    ref
  )
  const { openApp } = useAppsApi()
  const { participant, appId, appLabel } = props.toast.content

  if (!participant) return

  return (
    <StyledToastContainer {...toastProps} ref={ref}>
      <HStack
        justify="center"
        alignItems="center"
        {...contentProps}
        padding={14}
        gap={0}
      >
        <Div {...titleProps} marginRight={0.5}>
          {t('appOpened.description', {
            name: participant.name || t('defaultName'),
            label: appLabel,
          })}
        </Div>
        <Button
          size="sm"
          variant="text"
          className={css({
            color: 'primary.300',
          })}
          onPress={(e) => {
            openApp(appId).catch((error) =>
              reportError('generic_failure', error, { context: 'join_app' })
            )
            closeButtonProps.onPress?.(e)
          }}
        >
          {t('appOpened.cta')}
        </Button>
        <Button square size="sm" invisible {...closeButtonProps}>
          <RiCloseLine size={18} color="white" />
        </Button>
      </HStack>
    </StyledToastContainer>
  )
}
