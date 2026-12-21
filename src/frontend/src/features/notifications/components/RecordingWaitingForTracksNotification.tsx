import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Text } from '@/primitives'
import { css } from '@/styled-system/css'
import { HStack } from '@/styled-system/jsx'
import { RecordingMode } from '@/features/recording'
import { useRecordingWaitingForTracks } from '@/features/recording/hooks/useRecordingWaitingForTracks'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { clearScreenReaderAnnouncement } from '@/stores/screenReaderAnnouncer'
import { StyledToastContainer } from './StyledToastContainer'

export const RecordingWaitingForTracksNotification = () => {
  const { t } = useTranslation('notifications')
  const isTranscriptWaiting = useRecordingWaitingForTracks(
    RecordingMode.Transcript
  )
  const isScreenRecordingWaiting = useRecordingWaitingForTracks(
    RecordingMode.ScreenRecording
  )

  const isWaiting = isTranscriptWaiting || isScreenRecordingWaiting
  const message = t(
    isTranscriptWaiting
      ? 'transcript.waitingForTracks'
      : 'screenRecording.waitingForTracks'
  )

  const announce = useScreenReaderAnnounce()

  // The toast mounts together with its text, so a live region of its own is
  // not announced. Use the announcer that is already in the page instead.
  // Empty it when the toast goes away, so the message is not left in the page.
  useEffect(() => {
    if (!isWaiting) return
    announce(message)
    return () => clearScreenReaderAnnouncement(message)
  }, [isWaiting, message, announce])

  if (!isWaiting) return null

  return (
    <StyledToastContainer>
      <HStack padding={14}>
        <Text
          margin={false}
          className={css({
            maxWidth: '22rem',
            wordBreak: 'break-word',
            overflowWrap: 'break-word',
            whiteSpace: 'normal',
          })}
        >
          {message}
        </Text>
      </HStack>
    </StyledToastContainer>
  )
}
