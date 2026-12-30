import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { RiMicLine, RiMicOffLine } from '@remixicon/react'
import { TrackSource } from '@livekit/protocol'
import { styled } from '@/styled-system/jsx'
import { pushToTalkStore } from '@/stores/pushToTalk'
import { useCanPublishTrack } from '@/features/rooms/livekit/hooks/useCanPublishTrack'
import { useCannotUseDevice } from '@/features/rooms/livekit/hooks/useCannotUseDevice'
import { useDeviceMissing } from '@/features/rooms/livekit/hooks/useDeviceMissing'
import { useIsMobile } from '@/utils/useIsMobile'
import { formatPushToTalkKeyLabel } from '../utils'

const Pill = styled('div', {
  base: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '0.45rem',
    padding: '0.3rem 0.75rem',
    borderRadius: '9999px',
    fontSize: '0.8125rem',
    fontWeight: 500,
    lineHeight: 1.2,
    userSelect: 'none',
    pointerEvents: 'none',
    transition:
      'background-color 150ms ease, color 150ms ease, border-color 150ms ease',
    marginBottom: '-0.35rem',
    zIndex: 99,
    border: '1px solid',
  },
  variants: {
    active: {
      true: {
        backgroundColor: 'primary.600',
        borderColor: 'primary.400',
        color: 'white',
      },
      false: {
        backgroundColor: 'rgba(18, 22, 33, 0.82)',
        borderColor: 'rgba(255, 255, 255, 0.16)',
        color: 'rgba(255, 255, 255, 0.88)',
      },
    },
  },
})

const KeyCap = styled('kbd', {
  base: {
    fontFamily: 'monospace',
    fontSize: '0.75rem',
    padding: '0.1rem 0.4rem',
    borderRadius: '4px',
    border: '1px solid rgba(255, 255, 255, 0.28)',
    backgroundColor: 'rgba(255, 255, 255, 0.14)',
  },
})

export const PushToTalkStatusPill = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'pushToTalk' })
  const { enabled, keyCode, isTalking } = useSnapshot(pushToTalkStore)
  const isMobile = useIsMobile()
  const canPublishMic = useCanPublishTrack(TrackSource.MICROPHONE)
  const cannotUseMic = useCannotUseDevice('audioinput')
  const micMissing = useDeviceMissing('audioinput')

  if (!enabled || !canPublishMic || cannotUseMic || micMissing) {
    return null
  }

  const keyLabel = formatPushToTalkKeyLabel(keyCode)

  return (
    <Pill active={isTalking} role="status" aria-live="polite">
      {isTalking ? <RiMicLine size={15} /> : <RiMicOffLine size={15} />}
      {isMobile ? (
        <span>
          {isTalking ? t('pill.speakingMobile') : t('pill.idleMobile')}
        </span>
      ) : (
        <>
          <span>{isTalking ? t('pill.speaking') : t('pill.idle')}</span>
          <KeyCap>{keyLabel}</KeyCap>
        </>
      )}
    </Pill>
  )
}
