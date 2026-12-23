import { useTranslation } from 'react-i18next'
import { useConfig } from '@/api/useConfig'
import { getInstanceLanguages, languageLabels } from './languages'

export const useLanguageLabels = () => {
  const { i18n } = useTranslation()
  const { data: config } = useConfig()
  const languagesList = getInstanceLanguages(config).languages.map((lang) => ({
    key: lang,
    value: lang,
    label: languageLabels[lang],
    lang,
  }))
  return {
    languagesList,
    currentLanguage: {
      key: i18n.language,
      label: languageLabels[i18n.language],
    },
  }
}
