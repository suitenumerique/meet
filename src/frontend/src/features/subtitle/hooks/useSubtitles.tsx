import { useSnapshot } from 'valtio'
import { layoutStore } from '@/stores/layout'
import { useToggleSubtitle } from '../api/toggleSubtitle'
import { useRoomData } from '@/features/rooms/livekit/hooks/useRoomData'
import { useRoomContext } from '@livekit/components-react'
import { useEffect } from 'react'
import { RoomEvent } from 'livekit-client'

export const useSubtitles = () => {
  const layoutSnap = useSnapshot(layoutStore)

  const room = useRoomContext()
  const apiRoomData = useRoomData()
  const { mutate, mutateAsync, isPending } = useToggleSubtitle()

  const toggleSubtitles = async () => {
    const enabled = !layoutSnap.showSubtitles

    if (apiRoomData?.livekit) {
      const params = {
        id: apiRoomData.livekit.room,
        token: apiRoomData.livekit.token,
        enabled,
      }
      // Closing must not wait for the API, nor fail with it.
      if (enabled) await mutateAsync(params)
      else mutate(params)
    }

    layoutStore.showSubtitles = enabled
  }

  useEffect(() => {
    if (!room) return

    const closeSubtitles = () => {
      layoutStore.showSubtitles = false
    }
    room.on(RoomEvent.Disconnected, closeSubtitles)
    return () => {
      room.off(RoomEvent.Disconnected, closeSubtitles)
    }
  }, [room])

  return {
    areSubtitlesOpen: layoutSnap.showSubtitles,
    toggleSubtitles,
    areSubtitlesPending: isPending,
  }
}
