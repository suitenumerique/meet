import { useTranslation } from 'react-i18next'
import {
  useRoomContext,
  useParticipantAttribute,
} from '@livekit/components-react'
import { useConfig } from '@/api/useConfig'
import { Icon, ToggleButton } from '@/primitives'
import { reportError } from '@/features/analytics/telemetry'
import { useAppsApi } from '../api/useAppsApi'
import { useAppParticipantCounts } from '../hooks/useAppParticipantCounts'

/**
 * One highlighted button per app someone in the meeting has open, showing
 * how many have it open; pressing it opens the app for this participant.
 */
export const AppsControlButtons = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const { data } = useConfig()
  const room = useRoomContext()
  const localAppId = useParticipantAttribute('app', {
    participant: room.localParticipant,
  })
  const counts = useAppParticipantCounts()
  const { openApp } = useAppsApi()

  return (
    <>
      {data?.apps
        ?.filter((app) => counts.get(app.id))
        .map((app) => {
          const label = t('join', {
            label: app.label,
            count: counts.get(app.id),
          })
          return (
            <ToggleButton
              key={app.id}
              variant="primaryDark"
              aria-label={label}
              tooltip={label}
              isSelected
              onPress={() => {
                if (localAppId === app.id) return
                openApp(app.id).catch((e) =>
                  reportError('generic_failure', e, { context: 'join_app' })
                )
              }}
            >
              <Icon name={app.icon} />
              <span aria-hidden="true">{counts.get(app.id)}</span>
            </ToggleButton>
          )
        })}
    </>
  )
}
