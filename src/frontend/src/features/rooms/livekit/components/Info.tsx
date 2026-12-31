import { useTranslation } from 'react-i18next'
import { useEffect, useMemo } from 'react'
import { css } from '@/styled-system/css'
import { Bold, Button, Div, Text, Icon } from '@/primitives'
import { getRouteUrl } from '@/navigation/getRouteUrl'
import { useRoomData } from '../hooks/useRoomData'
import { formatPinCode } from '../../utils/telephony'
import { useTelephony } from '../hooks/useTelephony'
import { useCopyRoomToClipboard } from '../hooks/useCopyRoomToClipboard'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { ParticipantsCollapsibleSection } from '@/features/participants/components/ParticipantsCollapsibleSection'
import { sidePanelScrollArea } from '@/features/rooms/livekit/components/sidePanelScrollArea'

export const Info = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'info' })

  const data = useRoomData()
  const roomUrl = data?.slug ? getRouteUrl('room', data.slug) : ''

  const telephony = useTelephony()

  const isTelephonyReadyForUse = useMemo(() => {
    return telephony?.enabled && data?.pin_code
  }, [telephony?.enabled, data?.pin_code])

  const {
    isCopied,
    copyRoomToClipboard,
    isRoomUrlCopied,
    copyRoomUrlToClipboard,
  } = useCopyRoomToClipboard(data)

  // The buttons tell it in their text, which screen readers do not read
  // again on their own.
  const announce = useScreenReaderAnnounce()
  useEffect(() => {
    if (isCopied) announce(t('roomInformation.button.copied'))
  }, [isCopied, announce, t])
  useEffect(() => {
    if (isRoomUrlCopied) announce(t('roomInformation.address.copied'))
  }, [isRoomUrlCopied, announce, t])

  return (
    <Div
      display="flex"
      className={sidePanelScrollArea({ inset: 'xs' })}
      flexGrow={1}
      flexDirection="column"
      alignItems="stretch"
    >
      {/* The main action of the panel: everything needed to join, at once. */}
      <Button
        fullWidth
        variant={isCopied ? 'success' : 'primary'}
        onPress={copyRoomToClipboard}
        data-attr="copy-info-sidepannel"
        className={css({
          minHeight: '3rem',
          flexShrink: 0,
          // the space a section leaves under itself, as in the participants list
          marginBottom: '0.9375rem',
        })}
      >
        <Icon name={isCopied ? 'checkmark-1' : 'copy'} />
        {isCopied
          ? t('roomInformation.button.copied')
          : t('roomInformation.button.copy')}
      </Button>
      <ParticipantsCollapsibleSection
        heading={t('roomInformation.title')}
        isList={false}
        defaultOpen={false}
      >
        <div
          className={css({
            display: 'flex',
            flexDirection: 'column',
            gap: '0.15rem',
            width: 'full',
            paddingY: '0.25rem',
          })}
        >
          <Text as="p" variant="smNote" wrap="pretty">
            {roomUrl.replace(/^https?:\/\//, '')}
          </Text>
          {isTelephonyReadyForUse && (
            <>
              <Text as="p" variant="smNote" wrap="pretty">
                <Bold>{t('roomInformation.phone.call')}</Bold> (
                {telephony?.country}) {telephony?.internationalPhoneNumber}
              </Text>
              <Text as="p" variant="smNote" wrap="pretty">
                <Bold>{t('roomInformation.phone.pinCode')}</Bold>{' '}
                {formatPinCode(data?.pin_code)}
              </Text>
            </>
          )}
        </div>
        <Button
          fullWidth
          size="sm"
          variant={isRoomUrlCopied ? 'success' : 'bordered'}
          onPress={copyRoomUrlToClipboard}
          data-attr="copy-address-sidepannel"
          className={css({ marginTop: '0.5rem', marginBottom: '0.25rem' })}
        >
          <Icon name={isRoomUrlCopied ? 'checkmark-1' : 'copy'} size={20} />
          {isRoomUrlCopied
            ? t('roomInformation.address.copied')
            : t('roomInformation.address.copy')}
        </Button>
      </ParticipantsCollapsibleSection>
    </Div>
  )
}
