// Map frontend language codes to backend language codes

export type BackendLanguage =
  | 'en-us'
  | 'fr-fr'
  | 'nl-nl'
  | 'de-de'
  | 'es-es'
  | 'pt-br'
  | 'th-th'
export type FrontendLanguage =
  | 'en'
  | 'fr'
  | 'nl'
  | 'de'
  | 'es'
  | 'pt'
  | 'th'

const frontendToBackendMap: Record<FrontendLanguage, BackendLanguage> = {
  en: 'en-us',
  fr: 'fr-fr',
  nl: 'nl-nl',
  de: 'de-de',
  es: 'es-es',
  pt: 'pt-br',
  th: 'th-th',
}

export const convertToBackendLanguage = (
  frontendLang: string = 'fr'
): BackendLanguage => {
  return frontendToBackendMap[frontendLang as FrontendLanguage]
}
