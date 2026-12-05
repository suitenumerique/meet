import i18n from 'i18next'
import { renderToStaticMarkup } from 'react-dom/server'
import { initReactI18next } from 'react-i18next'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import { useConfig } from '@/api/useConfig'
import rooms from '@/locales/en/rooms.json'
import { LimitDescription } from './LimitDescription'

vi.mock('@/api/useConfig', () => ({ useConfig: vi.fn() }))

beforeAll(async () => {
  await i18n.use(initReactI18next).init({
    lng: 'en',
    resources: { en: { rooms } },
  })
})

describe('transcription description', () => {
  it.each([
    [7_200_000, 'Transcribe up to 2 hours of meeting time'],
    [undefined, 'Transcribe your meeting without a time limit'],
  ])('discloses audio recording with duration %s', (duration, description) => {
    vi.mocked(useConfig).mockReturnValue({
      data: { recording: { max_duration: duration } },
    } as ReturnType<typeof useConfig>)

    const documentation = 'https://example.com/transcription'
    const html = renderToStaticMarkup(
      <LimitDescription
        keyPrefix="transcript"
        supportArticleLink={documentation}
      />
    )

    expect(html).toContain(description + ', audio recording included.')
    expect(html).toContain(`href="${documentation}"`)
    expect(html).toContain('>Read the documentation')
    expect(html).toContain(
      'aria-label="Read the documentation about transcription'
    )
  })
})
