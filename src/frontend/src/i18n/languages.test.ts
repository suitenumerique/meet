import { describe, expect, it } from 'vitest'
import {
  bundledLanguages,
  getInstanceLanguages,
  pickLanguage,
  toBundledLanguage,
} from './languages'

describe('toBundledLanguage', () => {
  it('finds the translation of a backend or browser language code', () => {
    expect(toBundledLanguage('fr')).toBe('fr')
    expect(toBundledLanguage('fr-fr')).toBe('fr')
    expect(toBundledLanguage('pt-BR')).toBe('pt')
  })

  it('finds none for a language that is not translated', () => {
    expect(toBundledLanguage('it-it')).toBeUndefined()
    expect(toBundledLanguage('')).toBeUndefined()
  })
})

describe('getInstanceLanguages', () => {
  it('serves the languages the backend lists, in its order', () => {
    expect(
      getInstanceLanguages({
        LANGUAGES: [
          ['fr-fr', 'French'],
          ['en-us', 'English'],
        ],
        LANGUAGE_CODE: 'fr-fr',
      })
    ).toEqual({
      languages: ['fr', 'en'],
      defaultLanguage: 'fr',
      backendCodes: { fr: 'fr-fr', en: 'en-us' },
    })
  })

  it('leaves out a translation the backend does not list', () => {
    const { languages } = getInstanceLanguages({
      LANGUAGES: [
        ['en-us', 'English'],
        ['fr-fr', 'French'],
      ],
      LANGUAGE_CODE: 'en-us',
    })
    expect(bundledLanguages).toContain('pt')
    expect(languages).not.toContain('pt')
  })

  it('leaves out a language of the backend that is not translated', () => {
    expect(
      getInstanceLanguages({
        LANGUAGES: [
          ['it-it', 'Italian'],
          ['de-de', 'German'],
          ['en-us', 'English'],
        ],
        LANGUAGE_CODE: 'it-it',
      })
    ).toEqual({
      languages: ['de', 'en'],
      // The default language is not translated: the next one by priority.
      defaultLanguage: 'de',
      backendCodes: { de: 'de-de', en: 'en-us' },
    })
  })

  it('keeps the first of two codes that share a translation', () => {
    const { languages, backendCodes } = getInstanceLanguages({
      LANGUAGES: [
        ['pt-br', 'Brazilian Portuguese'],
        ['pt-pt', 'Portuguese'],
      ],
      LANGUAGE_CODE: 'pt-pt',
    })
    expect(languages).toEqual(['pt'])
    expect(backendCodes).toEqual({ pt: 'pt-br' })
  })

  it.each([
    ['the config could not be fetched', undefined],
    ['the backend does not list its languages', { LANGUAGE_CODE: 'en-us' }],
    [
      'no language of the backend is translated',
      { LANGUAGES: [['it-it', 'Italian'] as [string, string]] },
    ],
  ])('serves every translation when %s', (_, config) => {
    expect(getInstanceLanguages(config)).toEqual({
      languages: bundledLanguages,
      defaultLanguage: 'fr',
      backendCodes: {},
    })
  })
})

describe('pickLanguage', () => {
  const instanceLanguages = getInstanceLanguages({
    LANGUAGES: [
      ['en-us', 'English'],
      ['fr-fr', 'French'],
      ['de-de', 'German'],
    ],
    LANGUAGE_CODE: 'en-us',
  })

  it('picks the first language of the visitor the instance serves', () => {
    expect(pickLanguage(['de-AT', 'de', 'fr'], instanceLanguages)).toBe('de')
  })

  it('skips a translation the instance does not serve', () => {
    expect(pickLanguage(['pt-BR', 'pt', 'fr-FR'], instanceLanguages)).toBe('fr')
  })

  it('falls back on the default language of the instance', () => {
    expect(pickLanguage(['pt-BR', 'it'], instanceLanguages)).toBe('en')
    expect(pickLanguage([], instanceLanguages)).toBe('en')
  })
})
