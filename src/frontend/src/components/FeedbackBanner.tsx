import { css } from '@/styled-system/css'
import { useTranslation } from 'react-i18next'
import { Text, Icon, ExternalLink } from '@/primitives'
import { useConfig } from '@/api/useConfig'

export const FeedbackBanner = () => {
  const { t } = useTranslation()
  const { data } = useConfig()

  if (!data?.feedback?.url) return

  return (
    <div
      className={css({
        width: '100%',
        backgroundColor: 'brand.050',
        color: 'brand.700',
        display: { base: 'none', sm: 'flex' },
        justifyContent: 'center',
        padding: '0.5rem 0',
      })}
    >
      <div
        className={css({
          display: 'inline-flex',
          gap: '0.5rem',
          alignItems: 'center',
        })}
      >
        <Icon name="error" size={20} />
        <Text as="p" variant="sm">
          {t('feedback.context')}
        </Text>
        <div
          className={css({
            display: 'flex',
            alignItems: 'center',
            gap: '3xs',
          })}
        >
          <ExternalLink href={data?.feedback?.url} size="sm">
            {t('feedback.cta')}
          </ExternalLink>
        </div>
      </div>
    </div>
  )
}
