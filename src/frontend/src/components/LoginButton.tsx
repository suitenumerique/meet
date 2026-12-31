import { LinkButton } from '@/primitives'
import { useTranslation } from 'react-i18next'
import { useConfig } from '@/api/useConfig'
import { ProConnectButton } from './ProConnectButton'
import { authUrl } from '@/features/auth/utils/authUrl'

type LoginButtonProps = {
  proConnectHint?: boolean // Hide hint in layouts where space doesn't allow it.
  // Where signing in is not the main action. The ProConnect button keeps its
  // own look, which is not ours to change.
  variant?: 'primary' | 'secondary'
}

export const LoginButton = ({
  proConnectHint = true,
  variant = 'primary',
}: LoginButtonProps) => {
  const { t } = useTranslation('global', { keyPrefix: 'login' })
  const { data } = useConfig()

  if (data?.use_proconnect_button) {
    return <ProConnectButton hint={proConnectHint} />
  }

  return (
    <LinkButton href={authUrl()} data-attr="login" variant={variant}>
      {t('buttonLabel')}
    </LinkButton>
  )
}
