import { css } from '@/styled-system/css'
import { useTranslation } from 'react-i18next'
import { useMemo, useRef, useEffect } from 'react'
import { Text } from '@/primitives'
import {
  RecordingMode,
  useHasRecordingAccess,
  useRecordingStatuses,
} from '@/features/recording'
import { FeatureFlags } from '@/features/analytics/enums'
import { Button as RACButton } from 'react-aria-components'
import { useSidePanel } from '@/features/rooms/livekit/hooks/useSidePanel'
import { useRoomMetadata } from '../hooks/useRoomMetadata'
import { RecordingStatusIcon } from './RecordingStatusIcon'
import { useIsRecording } from '@livekit/components-react'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'

export const RecordingStateToast = () => {
  const { t } = useTranslation('rooms', {
    keyPrefix: 'recordingStateToast',
  })

  const { openTranscript, openScreenRecording } = useSidePanel()

  const lastKeyRef = useRef('')
  const announce = useScreenReaderAnnounce()

  const hasTranscriptAccess = useHasRecordingAccess(
    RecordingMode.Transcript,
    FeatureFlags.Transcript
  )

  const hasScreenRecordingAccess = useHasRecordingAccess(
    RecordingMode.ScreenRecording,
    FeatureFlags.ScreenRecording
  )

  const {
    isStarted: isScreenRecordingStarted,
    isStarting: isScreenRecordingStarting,
    isActive: isScreenRecordingActive,
  } = useRecordingStatuses(RecordingMode.ScreenRecording)

  const {
    isStarted: isTranscriptStarted,
    isStarting: isTranscriptStarting,
    isActive: isTranscriptActive,
  } = useRecordingStatuses(RecordingMode.Transcript)

  const isStarted = isScreenRecordingStarted || isTranscriptStarted
  const isStarting = isTranscriptStarting || isScreenRecordingStarting

  const metadata = useRoomMetadata()
  const isRecording = useIsRecording()

  const key = useMemo(() => {
    if (!metadata?.recording_status || !metadata?.recording_mode) {
      return undefined
    }

    if (!isStarting && !isStarted) {
      return undefined
    }

    let status = metadata.recording_status

    if (isStarted && !isRecording) {
      status = 'starting'
    }

    return `${metadata.recording_mode}.${status}`
  }, [metadata, isStarted, isStarting, isRecording])

  // Update screen reader message only when the key actually changes
  // This prevents duplicate announcements caused by re-renders
  useEffect(() => {
    if (key && key !== lastKeyRef.current) {
      lastKeyRef.current = key
      const message = t(key)
      announce(message)
    }
  }, [announce, key, t])

  if (!key) return null

  const hasScreenRecordingAccessAndActive =
    isScreenRecordingActive && hasScreenRecordingAccess
  const hasTranscriptAccessAndActive = isTranscriptActive && hasTranscriptAccess

  return (
    <>
      {/* Visual banner (without aria-live to avoid duplicate announcements) */}
      <div
        className={css({
          display: 'flex',
          alignItems: 'center',
          paddingY: '3px',
          paddingLeft: '3px',
          paddingRight: '7px',
          // Tells everyone they are being recorded: it has to stand out
          // from the room, 3.19:1 against gray.900, with white text 5.39:1.
          backgroundColor: 'error.550',
          border: '1px solid',
          borderColor: 'error.550',
          color: 'white',
          borderRadius: '4px',
          // the focus ring of the room, brand.500, would be 1.21:1 on the red:
          // white is 5.39:1
          '& [data-focus-visible]': {
            outlineColor: 'white!',
          },
          gap: '3xs',
          '& svg': {
            width: '20px',
            height: '20px',
          },
        })}
      >
        <RecordingStatusIcon
          isStarted={isStarted}
          isTranscriptActive={isTranscriptActive}
        />

        {!hasScreenRecordingAccessAndActive &&
          !hasTranscriptAccessAndActive && (
            <Text
              variant={'sm'}
              className={css({
                fontWeight: '500 !important',
              })}
            >
              {t(key)}
            </Text>
          )}
        {hasScreenRecordingAccessAndActive && (
          <RACButton
            onPress={openScreenRecording}
            className={css({
              textStyle: 'sm !important',
              fontWeight: '500 !important',
              cursor: 'pointer',
            })}
          >
            {t(key)}
          </RACButton>
        )}
        {hasTranscriptAccessAndActive && (
          <RACButton
            onPress={openTranscript}
            className={css({
              textStyle: 'sm !important',
              fontWeight: '500 !important',
              cursor: 'pointer',
            })}
          >
            {t(key)}
          </RACButton>
        )}
      </div>
    </>
  )
}
