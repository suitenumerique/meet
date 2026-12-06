import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import { type LocalTrackPublication, RoomEvent, Track } from 'livekit-client'
import { useSnapshot } from 'valtio'
import { userPreferencesStore } from '@/stores/userPreferences'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'
import { IS_PIP_SUPPORTED, usePictureInPicture } from './usePictureInPicture'

const AUTO_PIP_ACTION = 'enterpictureinpicture' as MediaSessionAction

/**
 * Automatically opens the picture-in-picture window:
 *
 * - when the user switches to another tab: Chrome calls the Media Session
 *   "enterpictureinpicture" action handler, which may open picture-in-picture
 *   without a user gesture. This requires an active camera or microphone
 *   capture and the browser's "automatic picture-in-picture" setting to be
 *   enabled (it is by default);
 * - when the user starts sharing a tab or a window, which hides the meeting
 *   behind the shared surface. Sharing the entire screen is skipped, as the
 *   meeting stays visible on it.
 *
 * Controlled by the "auto picture-in-picture" user preference.
 */
export const useAutoPictureInPicture = () => {
  const room = useRoomContext()
  const { is_auto_picture_in_picture_enabled: isEnabled } =
    useSnapshot(userPreferencesStore)
  const { open } = usePictureInPicture()
  // Picture-in-picture unmounts the stage, which would reload an open app.
  const hasLocalApp = !!useLocalApp()

  useEffect(() => {
    if (
      !isEnabled ||
      !IS_PIP_SUPPORTED ||
      !('mediaSession' in navigator) ||
      hasLocalApp
    ) {
      return
    }

    try {
      navigator.mediaSession.setActionHandler(AUTO_PIP_ACTION, () => {
        void open()
      })
    } catch {
      // The browser does not know this action, ignore.
      return
    }

    return () => {
      try {
        navigator.mediaSession.setActionHandler(AUTO_PIP_ACTION, null)
      } catch {
        // The browser does not know this action, ignore.
      }
    }
  }, [isEnabled, open, hasLocalApp])

  useEffect(() => {
    if (!isEnabled || !IS_PIP_SUPPORTED || hasLocalApp) return

    const onTrackPublished = (publication: LocalTrackPublication) => {
      if (publication.source !== Track.Source.ScreenShare) return
      // Sharing the entire screen leaves the meeting visible on it, so only
      // open picture-in-picture when a tab or a window is shared. Browsers
      // that do not report the shared surface keep the previous behaviour.
      if (
        publication.track?.mediaStreamTrack.getSettings().displaySurface ===
        'monitor'
      )
        return
      void open()
    }
    room.on(RoomEvent.LocalTrackPublished, onTrackPublished)
    return () => {
      room.off(RoomEvent.LocalTrackPublished, onTrackPublished)
    }
  }, [room, isEnabled, open, hasLocalApp])
}
