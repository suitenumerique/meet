import {
  useParticipantAttribute,
  useRoomContext,
} from '@livekit/components-react'
import { useConfig } from '@/api/useConfig'

/** Return the app the local participant has open, or undefined. */
export const useLocalApp = () => {
  const room = useRoomContext()
  const { data } = useConfig()
  const appId = useParticipantAttribute('app', {
    participant: room.localParticipant,
  })
  return data?.apps?.find((app) => app.id === appId)
}
