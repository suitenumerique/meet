import { RoomEvent } from 'livekit-client'
import { useRemoteParticipants } from '@livekit/components-react'

/** Return how many remote participants have each app open, keyed by app id. */
export const useAppParticipantCounts = () => {
  const participants = useRemoteParticipants({
    updateOnlyOn: [RoomEvent.ParticipantAttributesChanged],
  })
  const counts = new Map<string, number>()
  for (const participant of participants) {
    const appId = participant.attributes.app
    if (appId) counts.set(appId, (counts.get(appId) ?? 0) + 1)
  }
  return counts
}
