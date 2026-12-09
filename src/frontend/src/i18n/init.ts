import i18n from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { initReactI18next } from 'react-i18next'
import LanguageDetector from 'i18next-browser-languagedetector'
const i18nDefaultNamespace = 'global'
const supportedLngs = ['en', 'fr', 'nl', 'de', 'es', 'pt'] as const
type SupportedLanguage = (typeof supportedLngs)[number]

// The language detector caches the resolved language in localStorage under
// this key. An entry means the user has a language preference: either an
// explicit choice, or a browser language the app supports.
const detectorStorageKey = 'i18nextLng'

const isSupportedLanguage = (language: string): language is SupportedLanguage =>
  (supportedLngs as readonly string[]).includes(language)

/**
 * Returns the language part of a BCP 47 tag ("en-us" → "en") when the app
 * supports it, null otherwise.
 */
export const toSupportedLanguage = (
  languageCode: string
): SupportedLanguage | null => {
  const language = languageCode.toLowerCase().split('-')[0]
  return isSupportedLanguage(language) ? language : null
}

const fallbackLng: SupportedLanguage = 'fr'

const getStartupNamespaces = () => {
  const { pathname } = window.location
  if (pathname === '/') return [i18nDefaultNamespace, 'home']
  if (pathname.startsWith('/sdk/')) return [i18nDefaultNamespace]
  // Most other paths are room links.
  return [i18nDefaultNamespace, 'rooms', 'recording']
}

i18n.setDefaultNamespace(i18nDefaultNamespace)
i18n
  .use(
    resourcesToBackend((language: string, namespace: string) => {
      return import(`../locales/${language}/${namespace}.json`)
    })
  )
  .use(initReactI18next)
  .use(LanguageDetector)
  .init({
    supportedLngs: [...supportedLngs],
    fallbackLng,
    ns: getStartupNamespaces(),
    defaultNS: i18nDefaultNamespace,
    detection: {
      order: ['localStorage', 'navigator'],
    },
    interpolation: {
      escapeValue: false,
    },
  })
  .then(() => {
    document.documentElement.setAttribute('lang', i18n.language || fallbackLng)
  })

i18n.on('languageChanged', (lang) => {
  document.documentElement.setAttribute('lang', lang)
})

/**
 * Applies the language configured on the backend as the default language of
 * the frontend, e.g. `LANGUAGE_CODE` from the config endpoint. It is skipped
 * when the user already has a language preference, so an explicit choice or
 * a supported browser language always wins.
 */
export const applyConfiguredDefaultLanguage = (
  languageCode: string | undefined
) => {
  const defaultLanguage = languageCode
    ? toSupportedLanguage(languageCode)
    : null
  if (!defaultLanguage) return
  if (localStorage.getItem(detectorStorageKey)) return
  void i18n.changeLanguage(defaultLanguage)
}
