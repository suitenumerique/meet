import { useEffect, useState } from 'react'
import { RoomEvent } from 'livekit-client'
import { useRoomContext } from '@livekit/components-react'
import { getClockOffset } from '../utils/getClockOffset'

/**
 * Milliseconds to add to this device's clock to match the server's.
 *
 * It is measured when the participant joins, so the component using it must be
 * mounted before the room connects.
 */
export const useClockOffset = (): number => {
  const room = useRoomContext()
  const [offset, setOffset] = useState(0)

  useEffect(() => {
    // Also emitted after a full reconnection, with a new `joinedAt`
    const measure = () => {
      const { joinedAt } = room.localParticipant
      if (joinedAt) setOffset(getClockOffset(joinedAt, Date.now()))
    }

    room.on(RoomEvent.SignalConnected, measure)
    return () => {
      room.off(RoomEvent.SignalConnected, measure)
    }
  }, [room])

  return offset
}
