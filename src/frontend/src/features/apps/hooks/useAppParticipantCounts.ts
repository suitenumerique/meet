import { RoomEvent } from 'livekit-client'
import { useRemoteParticipants } from '@livekit/components-react'

/**
 * Return how many other people in the meeting have each app open, keyed by
 * app id, read from each remote participant's `app` attribute. The local
 * participant is left out: the counts back "Join" invitations, which make no
 * sense for an app this participant already has open.
 */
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
