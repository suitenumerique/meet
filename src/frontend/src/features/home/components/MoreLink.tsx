import { Text, ExternalLink } from '@/primitives'
import { useTranslation } from 'react-i18next'
import { useConfig } from '@/api/useConfig'

const appTitle = import.meta.env.VITE_APP_TITLE ?? 'LaSuite Meet'

export const MoreLink = () => {
  const { t } = useTranslation('home')
  const { data } = useConfig()

  if (!data?.manifest_link) return null

  return (
    <Text as="p" variant="sm" style={{ padding: '1rem 0' }}>
      <ExternalLink
        href={data?.manifest_link}
        aria-label={t('moreLinkLabel', { appTitle })}
      >
        {t('moreLink')} {t('moreAbout', { appTitle })}
      </ExternalLink>
    </Text>
  )
}
