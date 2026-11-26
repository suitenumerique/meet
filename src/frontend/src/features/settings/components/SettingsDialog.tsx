import { Trans, useTranslation } from 'react-i18next'
import { useRef } from 'react'
import { Heading } from 'react-aria-components'
import { RiSettings3Line, RiDoorOpenLine } from '@remixicon/react'
import { useLanguageLabels } from '@/i18n/useLanguageLabels'
import { A, Badge, Dialog, type DialogProps, Field, H, P } from '@/primitives'
import { Tab, TabList, TabPanel, Tabs } from '@/primitives/Tabs'
import { text } from '@/primitives/Text.tsx'
import { css, cx } from '@/styled-system/css'
import { scrollbar } from '@/primitives/scrollbar'
import { useUser } from '@/features/auth/api/useUser'
import { LoginButton } from '@/components/LoginButton'
import { logout } from '@/features/auth/utils/logout'
import { useMediaQuery } from '@/features/rooms/livekit/hooks/useMediaQuery'
import { AppVersion } from './AppVersion'
import { RoomsTab } from './tabs/RoomsTab'

export type SettingsDialogProps = Pick<DialogProps, 'isOpen' | 'onOpenChange'>

enum SettingsDialogTabKey {
  GENERAL = 'general',
  ROOMS = 'rooms',
}

const tabsStyle = css({
  maxHeight: 'var(--settings-dialog-max-height)',
  width: '50rem', // fixme size copied from meet settings modal
  // fixme hacky solution to cancel modal padding, so the tab list fills the
  // modal from edge to edge
  margin: '-1.5rem',
  maxWidth: 'calc(100% + 3rem)',
  overflow: 'hidden',
  height: 'calc(100vh - 2rem)',
  borderRadius: 7, // modal radius, minus its border
})

const tabListContainerStyle = css({
  display: 'flex',
  flexDirection: 'column',
  backgroundColor: 'background.surface.tertiary',
  borderRight: '1px solid {colors.border.surface.primary}',
  paddingY: '1.5rem',
  paddingX: '1rem',
  // aligns the title with the label of the tabs
  '& > [slot=title]': {
    paddingLeft: '10px',
  },
})

const tabPanelContainerStyle = css({
  display: 'flex',
  flexGrow: '1',
  marginTop: '4rem',
  // the scrollbar of a tab is 8px wide, 2px away from the border of the dialog
  paddingRight: '2px',
  paddingBottom: '0.5rem',
  minWidth: 0,
  '& > [role=tabpanel]': {
    scrollbarGutter: 'stable',
    paddingRight: 'calc(3.5rem - 10px)',
  },
})

const tabPanelStyle = css({
  flexGrow: '1',
  minWidth: 0,
  overflowY: 'auto',
  paddingBottom: '1rem',
})

export const SettingsDialog = (props: SettingsDialogProps) => {
  const { t, i18n } = useTranslation('settings')
  const { user, isLoggedIn } = useUser()
  const { languagesList, currentLanguage } = useLanguageLabels()

  const dialogEl = useRef<HTMLDivElement>(null)
  const isWideScreen = useMediaQuery('(min-width: 800px)') // fixme - hardcoded 50rem in pixel

  const userDisplay =
    user?.full_name && user?.email
      ? `${user.full_name} (${user.email})`
      : user?.email

  const generalContent = (
    <div
      className={css({
        display: 'flex',
        flexDirection: 'column',
        minWidth: '360px',
        // Fills the tab panel, so that the version sits at its bottom
        minHeight: '100%',
      })}
    >
      <H lvl={2}>{t('account.heading')}</H>
      {isLoggedIn ? (
        <>
          <P>
            <Trans
              i18nKey="settings:account.currentlyLoggedAs"
              values={{ user: userDisplay }}
              components={[<Badge key="user-badge" />]}
            />
          </P>
          <P>
            <A onPress={logout}>{t('logout', { ns: 'global' })}</A>
          </P>
        </>
      ) : (
        <>
          <P>{t('account.youAreNotLoggedIn')}</P>
          <LoginButton />
        </>
      )}
      <H lvl={2}>{t('language.heading')}</H>
      <Field
        type="select"
        label={t('language.label')}
        items={languagesList}
        defaultSelectedKey={currentLanguage.key}
        onSelectionChange={(lang) => {
          i18n.changeLanguage(lang as string)
        }}
      />
      <AppVersion />
    </div>
  )

  // Without tabs there is no rail to host the heading, so keep the plain dialog.
  if (!isLoggedIn) {
    return (
      <Dialog title={t('dialog.heading')} {...props} role="dialog" type="flex">
        {generalContent}
      </Dialog>
    )
  }

  return (
    <Dialog innerRef={dialogEl} {...props} role="dialog" type="flex">
      <Tabs
        orientation="vertical"
        className={tabsStyle}
        defaultSelectedKey={SettingsDialogTabKey.GENERAL}
      >
        <div
          className={tabListContainerStyle}
          style={{
            flex: isWideScreen ? '0 0 16rem' : undefined,
            paddingTop: !isWideScreen ? '64px' : undefined,
          }}
        >
          {isWideScreen && (
            <Heading slot="title" level={1} className={text({ variant: 'h1' })}>
              {t('dialog.heading')}
            </Heading>
          )}
          <TabList border={false}>
            <Tab
              icon
              highlight
              id={SettingsDialogTabKey.GENERAL}
              aria-label={t(`tabs.${SettingsDialogTabKey.GENERAL}`)}
            >
              <RiSettings3Line />
              {isWideScreen && t(`tabs.${SettingsDialogTabKey.GENERAL}`)}
            </Tab>
            <Tab
              icon
              highlight
              id={SettingsDialogTabKey.ROOMS}
              aria-label={t(`tabs.${SettingsDialogTabKey.ROOMS}`)}
            >
              <RiDoorOpenLine />
              {isWideScreen && t(`tabs.${SettingsDialogTabKey.ROOMS}`)}
            </Tab>
          </TabList>
        </div>
        <div className={tabPanelContainerStyle}>
          <TabPanel
            id={SettingsDialogTabKey.GENERAL}
            className={cx(scrollbar, tabPanelStyle)}
          >
            {generalContent}
          </TabPanel>
          <RoomsTab id={SettingsDialogTabKey.ROOMS} />
        </div>
      </Tabs>
    </Dialog>
  )
}
