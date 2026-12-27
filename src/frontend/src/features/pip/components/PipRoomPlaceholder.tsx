import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { styled } from '@/styled-system/jsx'
import { usePictureInPicture } from '../hooks/usePictureInPicture'
import { Button, Text } from '@/primitives'
import { userPreferencesStore } from '@/stores/userPreferences'
import { openSettingsDialog } from '@/stores/settings'
import { SettingsDialogExtendedKey } from '@/features/settings'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { clearScreenReaderAnnouncement } from '@/stores/screenReaderAnnouncer'

export const PipRoomPlaceholder = () => {
  const { t } = useTranslation('rooms', {
    keyPrefix: 'pictureInPicture.placeholder',
  })
  const { close } = usePictureInPicture()
  const { is_auto_picture_in_picture_enabled: isAutoEnabled } =
    useSnapshot(userPreferencesStore)

  const announce = useScreenReaderAnnounce()
  const message = `${t('title')} ${t('description')}`

  // The placeholder mounts together with its text, so a live region of its own
  // would not be announced. Use the announcer that is already in the page, and
  // empty it when the call comes back, so the message is not left in the page.
  useEffect(() => {
    announce(message)
    return () => clearScreenReaderAnnouncement(message)
  }, [message, announce])

  return (
    <Container>
      <img
        src="/assets/pip.svg"
        alt=""
        width={300}
        height={72}
        aria-hidden="true"
        style={{
          marginBottom: '0.25rem',
        }}
      />
      <Text variant="body">{t('title')}</Text>
      <Text variant="sm" style={{ maxWidth: '312px' }}>
        {t('description')}
      </Text>
      <Button variant="primaryTextDark" onPress={close}>
        {t('bringBack')}
      </Button>
      {isAutoEnabled && (
        <Button
          size="sm"
          variant="text"
          onPress={() => openSettingsDialog(SettingsDialogExtendedKey.GENERAL)}
        >
          {t('disableAuto')}
        </Button>
      )}
    </Container>
  )
}

const Container = styled('div', {
  base: {
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    width: '100%',
    height: '100%',
    gap: '0.5rem',
    padding: '1.5rem',
    textAlign: 'center',
    color: 'white',
  },
})
