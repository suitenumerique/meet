import type { ApiConfig } from '@/api/useConfig'

/**
 * The translations shipped in `src/locales`, each named in its own language.
 * Shipping one is not enough to serve it: the backend lists the languages of
 * the instance, see `getInstanceLanguages`.
 */
export const languageLabels: Record<string, string> = {
  en: 'English',
  fr: 'Français',
  nl: 'Nederlands',
  de: 'Deutsch',
  es: 'Español',
  pt: 'Português',
}

export const bundledLanguages = Object.keys(languageLabels)

// The source language of the translations, the only one sure to have every key.
export const fallbackLanguage = 'fr'

/**
 * The translation to read a language code in, if one is shipped:
 * 'fr' for 'fr-fr', 'pt' for 'pt-BR'.
 */
export const toBundledLanguage = (code: string): string | undefined => {
  const language = code.toLowerCase()
  return [language, language.split('-')[0]].find((candidate) =>
    bundledLanguages.includes(candidate)
  )
}

export type InstanceLanguages = {
  /** The translations the instance serves, by order of priority. */
  languages: string[]
  /** The one served when no language of the visitor is among them. */
  defaultLanguage: string
  /** The code the backend knows each of them by, such as `{ pt: 'pt-br' }`. */
  backendCodes: Record<string, string>
}

/**
 * Reads the languages of the instance from the config of the backend: its
 * `LANGUAGES` that have a translation here, and its `LANGUAGE_CODE` as the
 * default one.
 *
 * Without a usable list, every shipped translation is served: the config
 * could not be fetched, the backend is older than the frontend, or none of
 * its languages is translated.
 */
export const getInstanceLanguages = ({
  LANGUAGES = [],
  LANGUAGE_CODE = '',
}: Pick<ApiConfig, 'LANGUAGES' | 'LANGUAGE_CODE'> = {}): InstanceLanguages => {
  const backendCodes: Record<string, string> = {}
  for (const [code] of LANGUAGES) {
    const language = toBundledLanguage(code)
    // Two codes may share a translation: the backend lists them by priority.
    if (language && !(language in backendCodes)) backendCodes[language] = code
  }

  const languages = Object.keys(backendCodes)
  if (!languages.length) {
    return {
      languages: bundledLanguages,
      defaultLanguage: fallbackLanguage,
      backendCodes,
    }
  }

  const configuredDefault = toBundledLanguage(LANGUAGE_CODE)
  return {
    languages,
    defaultLanguage:
      configuredDefault && languages.includes(configuredDefault)
        ? configuredDefault
        : languages[0],
    backendCodes,
  }
}

/**
 * The language to serve a visitor: the first of their preferred ones the
 * instance serves, its default one otherwise.
 */
export const pickLanguage = (
  preferredCodes: readonly string[],
  { languages, defaultLanguage }: InstanceLanguages
): string => {
  for (const code of preferredCodes) {
    const language = toBundledLanguage(code)
    if (language && languages.includes(language)) return language
  }
  return defaultLanguage
}
