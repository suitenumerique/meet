import { useTranslation } from 'react-i18next'
import { Text } from '@/primitives'
import { ApiError } from '@/api/ApiError'

// Shown when a breakout action failed: the server's reason where it gave one,
// since retrying cannot clear a refusal, else an invitation to try again.
export const ErrorNote = ({ error }: { error?: Error | null }) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'breakout' })
  const body =
    error instanceof ApiError && typeof error.body === 'object'
      ? (error.body as Record<string, unknown> | null)
      : null
  // A field error, the participant cap's among them, carries no detail.
  const detail = [body?.detail, ...Object.values(body ?? {}).flat()].find(
    (value) => typeof value === 'string'
  )
  return (
    <Text variant="warning" role="alert">
      {typeof detail === 'string' ? detail : t('error')}
    </Text>
  )
}
