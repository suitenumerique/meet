import {
  Button,
  Dialog,
  DialogActions,
  DialogBody,
  DialogTitle,
  ExternalLink,
} from '@/primitives'
import { useTranslation } from 'react-i18next'
import { getOS, type OS } from '@/utils/os'

const SCREEN_CAPTURE_SETTINGS_LINKS: Partial<Record<OS, string>> = {
  macos:
    'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture',
  windows: 'ms-settings:privacy-graphicscaptureprogrammatic',
}

// todo - refactor it into a generic system
export const ScreenShareErrorModal = ({
  isOpen,
  onClose,
}: {
  isOpen: boolean
  onClose: () => void
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'error.screenShare' })
  const os = getOS()
  const settingsHref = SCREEN_CAPTURE_SETTINGS_LINKS[os]

  return (
    <Dialog
      isOpen={isOpen}
      role="alertdialog"
      aria-label={t('ariaLabel')}
      onClose={onClose}
    >
      {({ close }) => {
        return (
          <>
            <DialogTitle>{t('title')}</DialogTitle>
            <DialogBody>
              <p>
                {t('message')}{' '}
                {settingsHref && (
                  <>
                    {t('settingsInstructions')}{' '}
                    <ExternalLink
                      href={settingsHref}
                      color="primary"
                      aria-label={t(`settingsLabel.${os}`) + '-' + t('newTab')}
                    >
                      {t(`settingsLabel.${os}`)}
                    </ExternalLink>
                    .{' '}
                  </>
                )}
                {t('helpLinkText')}{' '}
                <ExternalLink
                  href="https://lasuite.crisp.help/fr/article/visio-probleme-de-presentation-1xkf799/"
                  aria-label={t('helpLinkLabel') + '-' + t('newTab')}
                  color="primary"
                >
                  {t('helpLinkLabel')}
                </ExternalLink>
                .
              </p>
            </DialogBody>
            <DialogActions>
              <Button onPress={close} size="sm" variant="primary">
                {t('closeButton')}
              </Button>
            </DialogActions>
          </>
        )
      }}
    </Dialog>
  )
}
