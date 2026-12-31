import { useTranslation } from 'react-i18next'
import { useRef } from 'react'
import { Heading } from 'react-aria-components'
import { RiDoorOpenLine } from '@remixicon/react'
import { useLanguageLabels } from '@/i18n/useLanguageLabels'
import { Dialog, type DialogProps, Field, H, Icon } from '@/primitives'
import { Tab, TabList, TabPanel, Tabs } from '@/primitives/Tabs'
import { scrollbar } from '@/primitives/scrollbar'
import { css, cx } from '@/styled-system/css'
import { useUser } from '@/features/auth/api/useUser'
import { useMediaQuery } from '@/features/rooms/livekit/hooks/useMediaQuery'
import { AppVersion } from './AppVersion'
import { AccountTab } from './tabs/AccountTab'
import { RoomsTab } from './tabs/RoomsTab'
import {
  contentStyle,
  sidebarStyle,
  SIDEBAR_WIDTH,
  tabsStyle,
} from './settingsDialogLayout'
import { SelectedTabTitle } from './SelectedTabTitle'

export type SettingsDialogProps = Pick<DialogProps, 'isOpen' | 'onOpenChange'>

enum SettingsDialogTabKey {
  ACCOUNT = 'account',
  GENERAL = 'general',
  ROOMS = 'rooms',
}

const tabPanelStyle = css({
  flexGrow: '1',
  minWidth: 0,
  overflowY: 'auto',
})

export const SettingsDialog = (props: SettingsDialogProps) => {
  const { t, i18n } = useTranslation('settings')
  const { isLoggedIn } = useUser()
  const { languagesList, currentLanguage } = useLanguageLabels()

  const dialogEl = useRef<HTMLDivElement>(null)
  const isWideScreen = useMediaQuery('(min-width: 800px)') // fixme - hardcoded 50rem in pixel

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

  return (
    <Dialog innerRef={dialogEl} {...props} role="dialog" type="flex">
      <Tabs
        orientation="vertical"
        className={tabsStyle}
        defaultSelectedKey={SettingsDialogTabKey.ACCOUNT}
      >
        <div
          className={sidebarStyle}
          style={{
            flex: isWideScreen ? `0 0 ${SIDEBAR_WIDTH}` : undefined,
          }}
        >
          {isWideScreen && (
            <Heading slot="title" level={1}>
              {t('dialog.heading')}
            </Heading>
          )}
          <TabList border={false}>
            <Tab
              icon
              highlight
              id={SettingsDialogTabKey.ACCOUNT}
              aria-label={t(`tabs.${SettingsDialogTabKey.ACCOUNT}`)}
            >
              <Icon name="user" />
              {isWideScreen && t(`tabs.${SettingsDialogTabKey.ACCOUNT}`)}
            </Tab>
            <Tab
              icon
              highlight
              id={SettingsDialogTabKey.GENERAL}
              aria-label={t(`tabs.${SettingsDialogTabKey.GENERAL}`)}
            >
              <Icon name="gear-rounded" />
              {isWideScreen && t(`tabs.${SettingsDialogTabKey.GENERAL}`)}
            </Tab>
            {/* The rooms of an account: nothing to list without one. */}
            {isLoggedIn && (
              <Tab
                icon
                highlight
                id={SettingsDialogTabKey.ROOMS}
                aria-label={t(`tabs.${SettingsDialogTabKey.ROOMS}`)}
              >
                <RiDoorOpenLine />
                {isWideScreen && t(`tabs.${SettingsDialogTabKey.ROOMS}`)}
              </Tab>
            )}
          </TabList>
        </div>
        <div className={contentStyle}>
          <SelectedTabTitle />
          {/* The same tab as in a meeting: the name, then the account. */}
          <AccountTab
            id={SettingsDialogTabKey.ACCOUNT}
            onOpenChange={props.onOpenChange}
          />
          <TabPanel
            id={SettingsDialogTabKey.GENERAL}
            className={cx(scrollbar, tabPanelStyle)}
          >
            {generalContent}
          </TabPanel>
          {isLoggedIn && <RoomsTab id={SettingsDialogTabKey.ROOMS} />}
        </div>
      </Tabs>
    </Dialog>
  )
}
