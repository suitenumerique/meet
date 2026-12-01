import { describe, expect, it } from 'vitest'
import { screenRecordingOptions } from './screenRecordingOptions'

describe('screenRecordingOptions', () => {
  it('asks for the metadata collector with a transcript', () => {
    expect(
      screenRecordingOptions({ transcribe: true, collectMetadata: true })
    ).toEqual({ transcribe: true, collect_metadata: true })
  })

  it('leaves the metadata collector out when it is disabled', () => {
    expect(
      screenRecordingOptions({ transcribe: true, collectMetadata: false })
    ).toEqual({ transcribe: true, collect_metadata: false })
  })

  it('does not ask for the metadata collector without a transcript', () => {
    expect(
      screenRecordingOptions({ transcribe: false, collectMetadata: true })
    ).toEqual({})
  })

  it('passes the language and encoding when set', () => {
    const encoding = { resolution: '1080p', profile: 'high' }
    expect(
      screenRecordingOptions({
        language: 'fr',
        transcribe: false,
        collectMetadata: true,
        encoding,
      })
    ).toEqual({ language: 'fr', encoding })
  })
})
