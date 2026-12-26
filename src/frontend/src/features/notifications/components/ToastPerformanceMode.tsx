import { useToast } from 'react-aria'
import { useEffect, useRef } from 'react'
import { useSnapshot } from 'valtio'
import { RiCloseLine } from '@remixicon/react'

import { type ToastProps } from './Toast'
import { HStack, VStack } from '@/styled-system/jsx'
import { useTranslation } from 'react-i18next'
import { Button, Text } from '@/primitives'
import { css } from '@/styled-system/css'
import { StyledToastContainer } from './StyledToastContainer'
import { NotificationType } from '../NotificationType'
import {
  disablePerformanceMode,
  enablePerformanceMode,
  performanceModeStore,
} from '@/stores/performanceMode'
import { captureEvent } from '@/features/analytics/telemetry'

type PerformanceNotificationType =
  | NotificationType.CpuConstrained
  | NotificationType.ConnectionConstrained
  | NotificationType.ConnectionRecovered

/** What the button of each toast does. Closing a toast leaves things as they are. */
const ACTIONS: Record<PerformanceNotificationType, () => void> = {
  // Low CPU mode is already on: refuse it
  [NotificationType.CpuConstrained]: () => {
    captureEvent('cpu-constrained-degradation-cancelled')
    disablePerformanceMode('cpu')
  },
  [NotificationType.ConnectionConstrained]: () => {
    captureEvent('connection-constrained-suggestion-accepted')
    enablePerformanceMode('connection', 'suggestion')
  },
  [NotificationType.ConnectionRecovered]: () => {
    captureEvent('connection-recovered-suggestion-accepted')
    disablePerformanceMode('connection')
    // We said the connection could take it: should it not, say so again.
    performanceModeStore.isLowConnectionSuggested = false
  },
}

/** A toast has nothing left to offer once its mode was changed from elsewhere. */
const IS_OUTDATED: Record<
  PerformanceNotificationType,
  (isEnabled: { cpu: boolean; connection: boolean }) => boolean
> = {
  [NotificationType.CpuConstrained]: ({ cpu }) => !cpu,
  [NotificationType.ConnectionConstrained]: ({ connection }) => connection,
  [NotificationType.ConnectionRecovered]: ({ connection }) => !connection,
}

/**
 * Toast of the performance modes: a message and the one thing to do about it.
 */
export function ToastPerformanceMode({
  state,
  ...props
}: Readonly<ToastProps>) {
  const toast = props.toast
  const type = toast.content.type as PerformanceNotificationType
  const { t } = useTranslation('notifications', { keyPrefix: type })
  const ref = useRef(null)
  const { toastProps, contentProps, closeButtonProps } = useToast(
    props,
    state,
    ref
  )

  const { cpu, connection } = useSnapshot(performanceModeStore)
  const isOutdated = IS_OUTDATED[type]({
    cpu: cpu.enabled,
    connection: connection.enabled,
  })
  // Covers the button of the toast as well as the switches of the settings
  useEffect(() => {
    if (isOutdated) state.close(toast.key)
  }, [isOutdated, state, toast.key])

  return (
    <StyledToastContainer {...toastProps} ref={ref}>
      <HStack alignItems="start" gap="0.5rem" padding={14}>
        <VStack
          justify="start"
          alignItems="self-start"
          {...contentProps}
          maxWidth="370px"
          gap="0.75rem"
        >
          <Text
            margin={false}
            className={css({
              wordBreak: 'break-word',
              overflowWrap: 'break-word',
              whiteSpace: 'normal',
            })}
          >
            {t('message')}
          </Text>
          <Button
            size="sm"
            variant="text"
            className={css({
              color: 'primary.300',
            })}
            onPress={ACTIONS[type]}
          >
            {t('action')}
          </Button>
        </VStack>
        <Button square size="sm" invisible {...closeButtonProps}>
          <RiCloseLine size={18} color="white" />
        </Button>
      </HStack>
    </StyledToastContainer>
  )
}
