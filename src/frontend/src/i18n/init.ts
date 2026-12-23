import i18n from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { initReactI18next } from 'react-i18next'
import { languageDetector, loadInstanceLanguages } from './languageDetector'
import { bundledLanguages, fallbackLanguage, pickLanguage } from './languages'
const i18nDefaultNamespace = 'global'

const getStartupNamespaces = () => {
  const { pathname } = window.location
  if (pathname === '/') return [i18nDefaultNamespace, 'home']
  if (pathname.startsWith('/sdk/')) return [i18nDefaultNamespace]
  // Most other paths are room links.
  return [i18nDefaultNamespace, 'rooms', 'recording']
}

i18n.setDefaultNamespace(i18nDefaultNamespace)
const initialization = i18n
  .use(
    resourcesToBackend((language: string, namespace: string) => {
      return import(`../locales/${language}/${namespace}.json`)
    })
  )
  .use(initReactI18next)
  .use(languageDetector)
  .init({
    // Every translation can be loaded: which ones are served is up to the
    // backend, see the language detector.
    supportedLngs: bundledLanguages,
    fallbackLng: fallbackLanguage,
    ns: getStartupNamespaces(),
    defaultNS: i18nDefaultNamespace,
    interpolation: {
      escapeValue: false,
    },
  })
  .then(() => {
    document.documentElement.setAttribute(
      'lang',
      i18n.language || fallbackLanguage
    )
  })

i18n.on('languageChanged', (lang) => {
  document.documentElement.setAttribute('lang', lang)
})

// A stored language is used without waiting for the config. Once both are
// there, a visitor whose language the instance does not serve moves to one
// it serves.
void Promise.all([loadInstanceLanguages(), initialization]).then(
  ([instanceLanguages]) => {
    if (instanceLanguages.languages.includes(i18n.language)) return
    return i18n.changeLanguage(
      pickLanguage(navigator.languages, instanceLanguages)
    )
  }
)
