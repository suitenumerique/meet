import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { css } from '@/styled-system/css'
import { styled } from '@/styled-system/jsx'
import { usePictureInPicture } from '../hooks/usePictureInPicture'
import { Button, Text } from '@/primitives'
import { userPreferencesStore } from '@/stores/userPreferences'
import { openSettingsDialog } from '@/stores/settings'
import { SettingsDialogExtendedKey } from '@/features/settings'

export const PipRoomPlaceholder = () => {
  const { t } = useTranslation('rooms', {
    keyPrefix: 'pictureInPicture.placeholder',
  })
  const { close } = usePictureInPicture()
  const { is_auto_picture_in_picture_enabled: isAutoEnabled } =
    useSnapshot(userPreferencesStore)

  return (
    <Container data-theme="dark">
      <img
        src="/assets/pip.svg"
        alt=""
        width={144}
        height={102}
        aria-hidden="true"
        className={css({ marginBottom: '1rem' })}
      />
      <Text
        variant="h2"
        margin={false}
        padding={false}
        className={css({ color: 'content.semantic.neutral.primary' })}
      >
        {t('title')}
      </Text>
      <Text
        variant="body"
        wrap="balance"
        className={css({
          maxWidth: '30rem',
          marginTop: '0.25rem',
          color: 'content.semantic.neutral.secondary',
        })}
      >
        {t('description')}
      </Text>
      {/* the main action: the other one only changes a preference */}
      <Button
        variant="primary"
        onPress={close}
        className={css({ marginTop: '1.5rem' })}
      >
        {t('bringBack')}
      </Button>
      {isAutoEnabled && (
        <Button
          size="sm"
          variant="primaryTextDark"
          onPress={() => openSettingsDialog(SettingsDialogExtendedKey.GENERAL)}
          // the container no longer sets a gap between its children
          className={css({
            marginTop: '0.75rem',
            color: 'content.semantic.neutral.tertiary!',
            fontWeight: 'normal!',
          })}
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
    padding: '1.5rem',
    textAlign: 'center',
  },
})
