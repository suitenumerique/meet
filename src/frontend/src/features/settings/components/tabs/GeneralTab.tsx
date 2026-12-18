import { Field, H } from '@/primitives'
import { useTranslation } from 'react-i18next'
import { useLanguageLabels } from '@/i18n/useLanguageLabels'
import { useChangeLanguage } from '@/i18n/useChangeLanguage'
import { TabPanel, type TabPanelProps } from '@/primitives/Tabs'
import { userPreferencesStore } from '@/stores/userPreferences'
import { useSnapshot } from 'valtio'
import { AppVersion } from '../AppVersion'

export type GeneralTabProps = Pick<TabPanelProps, 'id'>

export const GeneralTab = ({ id }: GeneralTabProps) => {
  const { t } = useTranslation('settings')
  const { languagesList, currentLanguage } = useLanguageLabels()
  const changeLanguage = useChangeLanguage()

  const userPreferencesSnap = useSnapshot(userPreferencesStore)

  return (
    <TabPanel padding={'md'} flex id={id}>
      <H lvl={2}>{t('language.heading')}</H>
      <Field
        type="select"
        label={t('language.label')}
        items={languagesList}
        defaultSelectedKey={currentLanguage.key}
        onSelectionChange={(lang) => {
          changeLanguage(lang as string)
        }}
      />
      <H lvl={2}>{t('preferences.title')}</H>
      <Field
        type="switch"
        label={t('preferences.idleDisconnectModal.label')}
        description={t('preferences.idleDisconnectModal.description')}
        isSelected={userPreferencesSnap.is_idle_disconnect_modal_enabled}
        onChange={(value) =>
          (userPreferencesStore.is_idle_disconnect_modal_enabled = value)
        }
        wrapperProps={{
          noMargin: true,
          fullWidth: true,
        }}
      />
      <Field
        type="switch"
        label={t('preferences.autoMuteLargeRoom.label')}
        description={t('preferences.autoMuteLargeRoom.description')}
        isSelected={userPreferencesSnap.is_auto_mute_large_room_enabled}
        onChange={(value) =>
          (userPreferencesStore.is_auto_mute_large_room_enabled = value)
        }
        wrapperProps={{
          noMargin: true,
          fullWidth: true,
        }}
      />
      <Field
        type="switch"
        label={t('preferences.autoPictureInPicture.label')}
        description={t('preferences.autoPictureInPicture.description')}
        isSelected={userPreferencesSnap.is_auto_picture_in_picture_enabled}
        onChange={(value) =>
          (userPreferencesStore.is_auto_picture_in_picture_enabled = value)
        }
        wrapperProps={{
          noMargin: true,
          fullWidth: true,
        }}
      />
      <AppVersion />
    </TabPanel>
  )
}
