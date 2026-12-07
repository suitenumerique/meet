import { useToast } from 'react-aria'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useRemoteParticipants } from '@livekit/components-react'
import { RoomEvent } from 'livekit-client'
import { RiCloseLine } from '@remixicon/react'
import { HStack } from '@/styled-system/jsx'
import { css } from '@/styled-system/css'
import { Button, Div } from '@/primitives'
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
  // The invitation stands while anyone else is in the app, so it names its
  // opener only while they are still in it.
  const openerIsIn = useRemoteParticipants({
    updateOnlyOn: [RoomEvent.ParticipantAttributesChanged],
  }).some(
    (p) => p.identity === participant?.identity && p.attributes.app === appId
  )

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
          {openerIsIn
            ? t('appOpened.description', {
                name: participant?.name || t('defaultName'),
                label: appLabel,
              })
            : t('appOpened.open', { label: appLabel })}
        </Div>
        <Button
          size="sm"
          variant="text"
          className={css({
            color: 'primary.300',
          })}
          onPress={(e) => {
            void openApp(appId)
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
