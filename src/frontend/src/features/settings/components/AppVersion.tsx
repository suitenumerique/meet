import { useTranslation } from 'react-i18next'
import { Text } from '@/primitives'
import { css } from '@/styled-system/css'

/**
 * Version of the frontend the user is running, as built into the bundle.
 * A tab left open across a deployment keeps showing the version it loaded.
 */
export const AppVersion = () => {
  const { t } = useTranslation('settings')
  return (
    <Text
      variant="xsNote"
      className={css({
        // Sits at the bottom of the panels laid out as a flex column
        marginTop: 'auto',
        paddingTop: '1.5rem',
      })}
    >
      {t('dialog.version', { version: __APP_VERSION__ })}
    </Text>
  )
}
