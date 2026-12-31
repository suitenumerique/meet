import { useTranslation } from 'react-i18next'

import { Text, ExternalLink } from '@/primitives'
import { useConfig } from '@/api/useConfig'
import { useHumanizeDuration } from '@/hooks/useHumanizeDuration'
import { useMemo } from 'react'

export const LimitDescription = ({
  keyPrefix,
  supportArticleLink,
}: {
  keyPrefix?: 'transcript' | 'screenRecording'
  supportArticleLink?: string
}) => {
  const { data } = useConfig()
  const { t } = useTranslation('rooms', { keyPrefix })

  const formatter = useHumanizeDuration()

  const maxRecordingDuration = useMemo(
    () => formatter(data?.recording?.max_duration),
    [data?.recording?.max_duration, formatter]
  )

  return (
    <Text variant="body" fullWidth>
      {maxRecordingDuration
        ? t('body', { max_duration: maxRecordingDuration })
        : t('bodyWithoutMaxDuration')}{' '}
      {supportArticleLink && (
        <ExternalLink href={supportArticleLink} aria-label={t('linkAriaLabel')}>
          {t('linkMore')}
        </ExternalLink>
      )}
    </Text>
  )
}
