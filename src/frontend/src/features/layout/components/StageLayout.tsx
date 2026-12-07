import { FocusLayoutContainer, useTracks } from '@livekit/components-react'
import { CarouselLayout } from '@/features/layout/components/CarouselLayout'
import { FocusLayout } from '@/features/layout/components/FocusLayout'
import { ParticipantTile } from '@/features/participantTile/components/ParticipantTile'
import { GridLayout } from '@/features/layout/components/GridLayout'
import {
  isEqualTrackRef,
  isTrackReference,
  log,
  type TrackReferenceOrPlaceholder,
} from '@livekit/components-core'
import { Track } from 'livekit-client'
import { useSnapshot } from 'valtio'
import { clearPinnedTrack, layoutStore, setPinnedTrack } from '@/stores/layout'
import { useEffect, useRef } from 'react'
import { AppStage } from '@/features/apps/components/AppStage'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { useTranslation } from 'react-i18next'

export const StageLayout = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const lastAutoFocusedScreenShareTrack =
    useRef<TrackReferenceOrPlaceholder | null>(null)
  // Set while an open app keeps off the stage the share it was focusing.
  const refocusShareAfterApp = useRef(false)

  const tracks = useTracks(
    [
      { source: Track.Source.Camera, withPlaceholder: true },
      { source: Track.Source.ScreenShare, withPlaceholder: false },
    ],
    { updateOnlyOn: [], onlySubscribed: false }
  )

  const screenShareTracks = tracks
    .filter(isTrackReference)
    .filter((track) => track.publication.source === Track.Source.ScreenShare)

  const { pinnedTrackRef } = useSnapshot(layoutStore)
  // The app this participant has open, which no one else's stage shows.
  const localApp = useLocalApp()
  const localAppId = localApp?.id
  const localAppLabel = localApp?.label

  // Opening an app clears the pin; a later pin of this participant's own takes
  // the focus spot back from the app until it is unpinned, as it does from a pin.
  // Where the share it focused held the stage, it also forgets that share, so
  // the share is focused again once the app is closed; a share the user had
  // unpinned stays off.
  useEffect(() => {
    if (!localAppId) return
    const share = lastAutoFocusedScreenShareTrack.current
    const shareOnStage =
      !!share && isEqualTrackRef(share, layoutStore.pinnedTrackRef)
    clearPinnedTrack()
    if (!shareOnStage) return
    lastAutoFocusedScreenShareTrack.current = null
    refocusShareAfterApp.current = true
  }, [localAppId])
  const appOnStage = pinnedTrackRef ? undefined : localApp

  // Say when the app opens or is left: the stage swaps with no other cue.
  const announce = useScreenReaderAnnounce()
  const previousApp = useRef({ id: localAppId, label: localAppLabel })
  useEffect(() => {
    const previous = previousApp.current
    previousApp.current = { id: localAppId, label: localAppLabel }
    if (previous.id === localAppId) return
    if (localAppId) announce(t('opened', { label: localAppLabel }))
    else announce(t('left', { label: previous.label }))
  }, [announce, localAppId, localAppLabel, t])

  const carouselTracks = tracks.filter(
    (track) => !isEqualTrackRef(track, pinnedTrackRef)
  )

  /* eslint-disable react-hooks/exhaustive-deps */
  // Code duplicated from LiveKit; this warning will be addressed in the refactoring.
  useEffect(() => {
    // If screen share tracks are published, and no pin is set explicitly, auto set the screen share.
    // An open app keeps the stage: only the participant's own pin takes it
    // back, and the share is focused once the app is closed.
    if (
      !localAppId &&
      screenShareTracks.some((track) => track.publication.isSubscribed) &&
      lastAutoFocusedScreenShareTrack.current === null
    ) {
      // A pin the user made while the app was open keeps the stage.
      if (!refocusShareAfterApp.current || !pinnedTrackRef) {
        log.debug('Auto set screen share focus:', {
          newScreenShareTrack: screenShareTracks[0],
        })
        setPinnedTrack(screenShareTracks[0])
      }
      lastAutoFocusedScreenShareTrack.current = screenShareTracks[0]
    } else if (
      lastAutoFocusedScreenShareTrack.current &&
      !screenShareTracks.some(
        (track) =>
          track.publication.trackSid ===
          lastAutoFocusedScreenShareTrack.current?.publication?.trackSid
      )
    ) {
      log.debug('Auto clearing screen share focus.')
      clearPinnedTrack()
      lastAutoFocusedScreenShareTrack.current = null
    }
    if (!localAppId) refocusShareAfterApp.current = false
    if (pinnedTrackRef && !isTrackReference(pinnedTrackRef)) {
      const updatedFocusTrack = tracks.find(
        (tr) =>
          tr.participant.identity === pinnedTrackRef.participant.identity &&
          tr.source === pinnedTrackRef.source
      )
      if (
        updatedFocusTrack !== pinnedTrackRef &&
        isTrackReference(updatedFocusTrack)
      ) {
        setPinnedTrack(updatedFocusTrack)
      }
    }
  }, [
    screenShareTracks
      .map(
        (ref) => `${ref.publication.trackSid}_${ref.publication.isSubscribed}`
      )
      .join(),
    pinnedTrackRef?.publication?.trackSid,
    tracks,
    localAppId,
  ])
  /* eslint-enable react-hooks/exhaustive-deps */

  return (
    <>
      {!pinnedTrackRef && !appOnStage ? (
        <div className="lk-grid-layout-wrapper" style={{ height: 'auto' }}>
          <GridLayout tracks={tracks} style={{ padding: 0 }}>
            <ParticipantTile />
          </GridLayout>
        </div>
      ) : (
        <div className="lk-focus-layout-wrapper" style={{ height: 'auto' }}>
          <FocusLayoutContainer style={{ padding: 0 }}>
            {/* An open app takes the focus spot, and every track the carousel. */}
            <CarouselLayout
              tracks={appOnStage ? tracks : carouselTracks}
              style={{
                minWidth: '200px',
              }}
            >
              <ParticipantTile />
            </CarouselLayout>
            {/* A pin hides the app rather than unmount it, so its frame and
                state survive until the pin is cleared. */}
            {localApp && (
              <div style={{ display: appOnStage ? 'contents' : 'none' }}>
                <AppStage app={localApp} />
              </div>
            )}
            {!appOnStage && <FocusLayout trackRef={pinnedTrackRef} />}
          </FocusLayoutContainer>
        </div>
      )}
    </>
  )
}
