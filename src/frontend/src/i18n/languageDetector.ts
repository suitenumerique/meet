import type { LanguageDetectorAsyncModule } from 'i18next'
import { getConfig } from '@/api/useConfig'
import {
  getInstanceLanguages,
  pickLanguage,
  toBundledLanguage,
  type InstanceLanguages,
} from './languages'

// The key of i18next-browser-languagedetector, which this detector replaces:
// visitors keep the language they had.
const STORAGE_KEY = 'i18nextLng'

const readStoredLanguage = () => {
  try {
    return toBundledLanguage(localStorage.getItem(STORAGE_KEY) ?? '')
  } catch {
    // Some browsers deny the storage to an embedded page.
    return undefined
  }
}

export const loadInstanceLanguages = (): Promise<InstanceLanguages> =>
  getConfig().then(getInstanceLanguages, () => getInstanceLanguages())

/**
 * Picks the language of the interface among those the backend lists.
 *
 * A visitor who already has a language starts in it at once: init.ts checks
 * it against that list once the config is there. The others wait for the
 * config, fetched from index.html before the bundle loads, so that their
 * browser languages are only matched with the languages of the instance.
 */
export const languageDetector: LanguageDetectorAsyncModule = {
  type: 'languageDetector',
  async: true,
  detect: async () =>
    readStoredLanguage() ??
    pickLanguage(navigator.languages, await loadInstanceLanguages()),
  cacheUserLanguage: (language) => {
    try {
      localStorage.setItem(STORAGE_KEY, language)
    } catch {
      // Without storage, the language is picked again on the next visit.
    }
  },
}
