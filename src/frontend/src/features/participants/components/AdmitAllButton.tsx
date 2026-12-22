import { Button } from '@/primitives'
import { useTranslation } from 'react-i18next'
import { RiCheckLine } from '@remixicon/react'
import { css } from '@/styled-system/css'
import { AdminOrOwnerOnly } from '@/features/rooms/components/AdminOrOwnerOnly'
import { useState } from 'react'
import type { WaitingParticipant } from '../api/listWaitingParticipants'

type AdmitAllButtonProps = {
  participants: Array<WaitingParticipant>
  onAdmitAll: (allowEntry: boolean) => Promise<void>
}

const AdmitAllButtonInner = ({
  participants,
  onAdmitAll,
}: AdmitAllButtonProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'participants.waiting' })
  const [isAdmitting, setIsAdmitting] = useState(false)

  if (!participants.length) return null

  const handleAdmitAll = async () => {
    setIsAdmitting(true)
    try {
      await onAdmitAll(true)
    } finally {
      setIsAdmitting(false)
    }
  }

  return (
    <Button
      aria-label={t('accept.all')}
      size="sm"
      fullWidth
      variant="tertiary"
      onPress={handleAdmitAll}
      isDisabled={isAdmitting}
      data-attr="participants-admit-all"
      className={css({
        marginBottom: '0.5rem',
      })}
    >
      <RiCheckLine size={16} />
      {t('accept.all')}
    </Button>
  )
}

export const AdmitAllButton = ({
  participants,
  onAdmitAll,
}: AdmitAllButtonProps) => {
  return (
    <AdminOrOwnerOnly>
      <AdmitAllButtonInner
        participants={participants}
        onAdmitAll={onAdmitAll}
      />
    </AdminOrOwnerOnly>
  )
}
