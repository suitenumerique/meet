import { useTranslation } from 'react-i18next'
import { useConfig } from '@/api/useConfig'
import { Icon, ToggleButton } from '@/primitives'
import { useAppsApi } from '../api/useAppsApi'
import { useAppParticipantCounts } from '../hooks/useAppParticipantCounts'

/**
 * One highlighted button per app someone in the meeting has open, showing
 * how many have it open; pressing it opens the app for this participant.
 */
export const AppsControlButtons = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const { data } = useConfig()
  const counts = useAppParticipantCounts()
  const { openApp } = useAppsApi()

  return (
    <>
      {data?.apps?.map((app) => {
        const count = counts.get(app.id)
        if (!count) return null
        const label = t('join', { label: app.label, count })
        return (
          <ToggleButton
            key={app.id}
            variant="primaryDark"
            aria-label={label}
            tooltip={label}
            isSelected
            onPress={() => openApp(app.id)}
          >
            <Icon name={app.icon} />
            <span aria-hidden="true">{count}</span>
          </ToggleButton>
        )
      })}
    </>
  )
}
