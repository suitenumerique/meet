import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { css } from '@/styled-system/css'
import { RecordingStateToast } from '@/features/recording/components/RecordingStateToast'
import { InfoToggle } from '../components/controls/InfoToggle'
import { RaisedHandsBadge } from '../components/RaisedHandsBadge'
import { useRoomData } from '../hooks/useRoomData'

/**
 * The time of the day, updated when the minute changes.
 */
const useCurrentTime = () => {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    let timeout: ReturnType<typeof setTimeout>
    const scheduleNextMinute = () => {
      const current = new Date()
      const untilNextMinute =
        60_000 - (current.getSeconds() * 1000 + current.getMilliseconds())
      timeout = setTimeout(() => {
        setNow(new Date())
        scheduleNextMinute()
      }, untilNextMinute)
    }
    scheduleNextMinute()
    return () => clearTimeout(timeout)
  }, [])

  return now
}

/**
 * Band reserved above the tiles of a room.
 *
 * On its left, what identifies the meeting: the time, its slug, and the button
 * opening its information. On its right, what is going on in it: for now the
 * state of a recording or of a transcription, then the raised hands.
 */
export const TopBar = () => {
  const { t, i18n } = useTranslation('rooms', { keyPrefix: 'topBar' })
  const now = useCurrentTime()
  const slug = useRoomData()?.slug

  const time = new Intl.DateTimeFormat(i18n.language, {
    hour: '2-digit',
    minute: '2-digit',
  }).format(now)

  return (
    <div
      role="group"
      aria-label={t('label')}
      data-theme="dark"
      className={css({
        position: 'absolute',
        top: 0,
        left: 0,
        right: 0,
        height: 'var(--sizes-room-top-bar)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: '1rem',
        // as the control bar
        paddingInline: '1.125rem',
        color: 'content.semantic.neutral.primary',
        textStyle: 'sm',
        fontWeight: 'medium',
      })}
    >
      <div
        className={css({
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          minWidth: 0,
        })}
      >
        <time
          dateTime={now.toISOString()}
          className={css({ fontVariantNumeric: 'tabular-nums' })}
        >
          {time}
        </time>
        {slug && (
          <>
            <span
              aria-hidden="true"
              className={css({
                width: '1px',
                height: '1rem',
                backgroundColor: 'content.semantic.neutral.tertiary',
              })}
            />
            <span
              className={css({
                minWidth: 0,
                // the name of the meeting stands out from the time
                fontSize: 'md',
                fontWeight: 'medium',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              })}
            >
              {slug}
            </span>
          </>
        )}
        <InfoToggle size="sm" iconSize={18} />
      </div>
      <div
        className={css({
          display: 'flex',
          alignItems: 'center',
          gap: '0.5rem',
          flexShrink: 0,
        })}
      >
        <RecordingStateToast />
        {/* always the last one, whatever else is shown */}
        <RaisedHandsBadge />
      </div>
    </div>
  )
}
