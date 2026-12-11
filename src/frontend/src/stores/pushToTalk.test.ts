import { describe, expect, it } from 'vitest'
import {
  DEFAULT_PUSH_TO_TALK_KEY_CODE,
  DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS,
  parsePushToTalkState,
} from './pushToTalk'

describe('pushToTalk store persistence parsing', () => {
  it('returns default values when nothing is stored', () => {
    expect(parsePushToTalkState(null)).toEqual({
      enabled: false,
      keyCode: DEFAULT_PUSH_TO_TALK_KEY_CODE,
      releaseDelayMs: DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS,
    })
  })

  it('parses valid persisted state', () => {
    expect(
      parsePushToTalkState(
        JSON.stringify({
          enabled: true,
          keyCode: 'ControlRight',
          releaseDelayMs: 400,
        })
      )
    ).toEqual({
      enabled: true,
      keyCode: 'ControlRight',
      releaseDelayMs: 400,
    })
  })

  it('falls back to defaults for invalid or reserved fields', () => {
    expect(
      parsePushToTalkState(
        JSON.stringify({
          enabled: 'yes',
          keyCode: 'Escape',
          releaseDelayMs: 9999,
        })
      )
    ).toEqual({
      enabled: false,
      keyCode: DEFAULT_PUSH_TO_TALK_KEY_CODE,
      releaseDelayMs: DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS,
    })
  })

  it('handles malformed JSON safely', () => {
    expect(parsePushToTalkState('{bad json')).toEqual({
      enabled: false,
      keyCode: DEFAULT_PUSH_TO_TALK_KEY_CODE,
      releaseDelayMs: DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS,
    })
  })
})
