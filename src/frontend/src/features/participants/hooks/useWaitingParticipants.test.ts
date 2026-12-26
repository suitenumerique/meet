import { describe, expect, it } from 'vitest'
import { sortWaitingParticipants } from './useWaitingParticipants'
import type { WaitingParticipant } from '../../participants/api/listWaitingParticipants'

describe('useWaitingParticipants', () => {
  describe('sortWaitingParticipants', () => {
    it('should sort participants by entered_at timestamp', () => {
      const participants: WaitingParticipant[] = [
        {
          id: 'participant-3',
          status: 'waiting',
          username: 'User 3',
          color: '#222222',
          entered_at: '2024-01-01T00:03:00Z',
        },
        {
          id: 'participant-1',
          status: 'waiting',
          username: 'User 1',
          color: '#000000',
          entered_at: '2024-01-01T00:01:00Z',
        },
        {
          id: 'participant-2',
          status: 'waiting',
          username: 'User 2',
          color: '#111111',
          entered_at: '2024-01-01T00:02:00Z',
        },
      ]

      const sorted = sortWaitingParticipants(participants)

      expect(sorted[0].id).toBe('participant-1')
      expect(sorted[1].id).toBe('participant-2')
      expect(sorted[2].id).toBe('participant-3')
    })

    it('should not mutate the original array', () => {
      const participants: WaitingParticipant[] = [
        {
          id: 'participant-2',
          status: 'waiting',
          username: 'User 2',
          color: '#111111',
          entered_at: '2024-01-01T00:02:00Z',
        },
        {
          id: 'participant-1',
          status: 'waiting',
          username: 'User 1',
          color: '#000000',
          entered_at: '2024-01-01T00:01:00Z',
        },
      ]

      const original = [...participants]
      sortWaitingParticipants(participants)

      expect(participants).toEqual(original)
    })

    it('should handle empty array', () => {
      const sorted = sortWaitingParticipants([])
      expect(sorted).toEqual([])
    })

    it('should handle single participant', () => {
      const participants: WaitingParticipant[] = [
        {
          id: 'participant-1',
          status: 'waiting',
          username: 'User 1',
          color: '#000000',
          entered_at: '2024-01-01T00:01:00Z',
        },
      ]

      const sorted = sortWaitingParticipants(participants)
      expect(sorted).toEqual(participants)
    })
  })
})
