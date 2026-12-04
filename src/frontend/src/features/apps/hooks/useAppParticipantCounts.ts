import { useMemo } from 'react'
import { RoomEvent } from 'livekit-client'
import { useParticipants } from '@livekit/components-react'

/**
 * Return how many people in the meeting have each app open, keyed by app id,
 * read from each participant's `app` attribute.
 */
export const useAppParticipantCounts = () => {
  const participants = useParticipants({
    updateOnlyOn: [RoomEvent.ParticipantAttributesChanged],
  })
  return useMemo(() => {
    const counts = new Map<string, number>()
    for (const participant of participants) {
      const appId = participant.attributes.app
      if (appId) counts.set(appId, (counts.get(appId) ?? 0) + 1)
    }
    return counts
  }, [participants])
}
