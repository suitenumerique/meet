import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiConfig } from '@/api/useConfig'
import { languageDetector } from './languageDetector'

const getConfig = vi.hoisted(() => vi.fn())

vi.mock('@/api/useConfig', () => ({ getConfig }))

const config: Pick<ApiConfig, 'LANGUAGES' | 'LANGUAGE_CODE'> = {
  LANGUAGES: [
    ['en-us', 'English'],
    ['fr-fr', 'French'],
  ],
  LANGUAGE_CODE: 'en-us',
}

const detect = languageDetector.detect as () => Promise<string>

const stubBrowser = ({
  stored,
  languages = [],
}: {
  stored?: string
  languages?: string[]
}) => {
  const storage = new Map(stored ? [['i18nextLng', stored]] : [])
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
  })
  vi.stubGlobal('navigator', { languages })
  return storage
}

beforeEach(() => {
  getConfig.mockReset().mockResolvedValue(config)
})

describe('languageDetector', () => {
  it('starts a returning visitor in their language without the config', async () => {
    stubBrowser({ stored: 'fr', languages: ['en-US'] })
    getConfig.mockReturnValue(new Promise(() => {}))

    await expect(detect()).resolves.toBe('fr')
  })

  it('picks the browser language of a new visitor when the backend lists it', async () => {
    stubBrowser({ languages: ['de-DE', 'fr-FR', 'en'] })

    await expect(detect()).resolves.toBe('fr')
  })

  it('does not pick a translation the backend does not list', async () => {
    stubBrowser({ languages: ['pt-BR', 'pt'] })

    await expect(detect()).resolves.toBe('en')
  })

  it('picks the default language of the backend when none matches', async () => {
    stubBrowser({ languages: ['it-IT'] })
    getConfig.mockResolvedValue({ ...config, LANGUAGE_CODE: 'fr-fr' })

    await expect(detect()).resolves.toBe('fr')
  })

  it('ignores a stored value that is not a translation', async () => {
    stubBrowser({ stored: 'cimode', languages: ['fr'] })

    await expect(detect()).resolves.toBe('fr')
  })

  it('picks among every translation when the config cannot be fetched', async () => {
    stubBrowser({ languages: ['pt-BR'] })
    getConfig.mockRejectedValue(new Error('Bad gateway'))

    await expect(detect()).resolves.toBe('pt')
  })

  it('works when the browser denies the storage', async () => {
    stubBrowser({ languages: ['fr'] })
    const denied = () => {
      throw new DOMException('Access is denied', 'SecurityError')
    }
    vi.stubGlobal('localStorage', { getItem: denied, setItem: denied })

    await expect(detect()).resolves.toBe('fr')
    expect(() => languageDetector.cacheUserLanguage?.('fr')).not.toThrow()
  })

  it('stores the language for the next visit', async () => {
    const storage = stubBrowser({})

    await languageDetector.cacheUserLanguage?.('fr')

    expect(storage.get('i18nextLng')).toBe('fr')
  })
})
