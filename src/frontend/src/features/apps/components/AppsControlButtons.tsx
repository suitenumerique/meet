import { useTranslation } from 'react-i18next'
import { css } from '@/styled-system/css'
import { useConfig } from '@/api/useConfig'
import { Button } from '@/primitives'
import { useAppsApi } from '../api/useAppsApi'
import { useAppParticipantCounts } from '../hooks/useAppParticipantCounts'
import { useLocalApp } from '../hooks/useLocalApp'
import { AppIcon } from './AppIcon'

// The primaryDark selected look, without a pressed state: joining is a
// one-shot action, so the button must not announce itself as pressed.
const highlighted = css({
  backgroundColor: 'primaryDark.700 !important',
  color: 'primaryDark.100 !important',
})

/**
 * One highlighted button per app other people in the meeting have open,
 * showing how many; pressing it opens the app for this participant. None for
 * the app they already have open: its stage bar holds the way out.
 */
export const AppsControlButtons = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const { data } = useConfig()
  const counts = useAppParticipantCounts()
  const localApp = useLocalApp()
  const { openApp } = useAppsApi()

  return (
    <>
      {data?.apps?.map((app) => {
        const count = counts.get(app.id)
        if (!count || app.id === localApp?.id) return null
        const label = t('join', { label: app.label, count })
        return (
          <Button
            key={app.id}
            variant="primaryDark"
            className={highlighted}
            aria-label={label}
            tooltip={label}
            tooltipType="delayed"
            onPress={() => openApp(app.id)}
          >
            <AppIcon name={app.icon} />
            <span aria-hidden="true">{count}</span>
          </Button>
        )
      })}
    </>
  )
}
