import React, { useMemo } from 'react'
import { useTracks } from '@livekit/components-react'
import { RoomEvent, Track } from 'livekit-client'
import { styled } from '@/styled-system/jsx'
import { PipFocusLayout } from './PipFocusLayout'
import { PipGridLayout } from './PipGridLayout'
import { PaginationControl } from '@/features/layout/components/PaginationControl'
import { useCarouselTiles } from '@/features/layout/hooks/useCarouselTiles'
import { PipScreenShareLayout } from './PipScreenShareLayout'
import { StageFrame } from './StageFrame'
import { usePages } from '../../hooks/usePages'
import { MAX_PIP_TILES } from '../../utils/pipGrid'
import {
  isTrackReference,
  TrackReferenceOrPlaceholder,
} from '@livekit/components-core'

/**
 * PipStage picks between three layouts:
 *   - Screen share mode (any screen share active):
 *     small camera tiles in a row at the top, large screen share below.
 *   - Grid mode  (3+ camera tracks, no screen share): adaptive tiling.
 *   - Focus mode (≤ 2 camera tracks, no screen share): one main track
 *     + one thumbnail overlay.
 *
 * The first two cut the camera tiles into pages, in the order of the carousel
 * of the main stage: see `orderCarouselTiles`.
 */
export const PipStage = () => {
  const tracks = useTracks(
    [
      { source: Track.Source.Camera, withPlaceholder: true },
      { source: Track.Source.ScreenShare, withPlaceholder: false },
    ],
    {
      // Speakers and raised hands change which tiles come first.
      updateOnlyOn: [
        RoomEvent.ActiveSpeakersChanged,
        RoomEvent.ParticipantAttributesChanged,
      ],
      onlySubscribed: false,
    }
  )

  const screenShareTrack = useMemo(() => {
    return tracks
      .filter((track) => isTrackReference(track))
      .find((track) => track.publication.source === Track.Source.ScreenShare)
  }, [tracks])

  const cameraTracks = useMemo(
    () =>
      tracks.filter(
        (track: TrackReferenceOrPlaceholder) =>
          track.source === Track.Source.Camera
      ),
    [tracks]
  )

  // The screen share takes the place of a tile: the camera row above it shows
  // one tile fewer than the grid.
  const tilesPerPage = screenShareTrack ? MAX_PIP_TILES - 1 : MAX_PIP_TILES
  const orderedCameraTracks = useCarouselTiles(cameraTracks, tilesPerPage)
  const pagination = usePages(orderedCameraTracks, tilesPerPage)

  if (tracks.length === 0) return null

  // Screen share active
  if (screenShareTrack) {
    // Solo presenter: screen share fills the area, camera as small thumbnail
    if (cameraTracks.length <= 1) {
      return (
        <StageFrame>
          <PipFocusLayout
            mainTrack={screenShareTrack}
            thumbnailTrack={cameraTracks[0]}
          />
        </StageFrame>
      )
    }
    // Multiple cameras: camera row at top, screen share below
    return (
      <PaginatedStage pagination={pagination}>
        <PipScreenShareLayout
          screenShareTrack={screenShareTrack}
          cameraTracks={pagination.items}
        />
      </PaginatedStage>
    )
  }

  // 3+ camera tracks → adaptive grid
  if (cameraTracks.length > 2) {
    return (
      <PaginatedStage pagination={pagination}>
        <PipGridLayout tracks={pagination.items} />
      </PaginatedStage>
    )
  }

  // ≤ 2 camera tracks → focus layout (main + optional thumbnail)
  const localCameraTrack = cameraTracks.find(
    (track) => track.participant?.isLocal
  )
  const remoteCameraTrack = cameraTracks.find(
    (track) => !track.participant?.isLocal
  )
  const mainTrack = remoteCameraTrack ?? localCameraTrack
  const thumbnailTrack =
    mainTrack === localCameraTrack ? undefined : localCameraTrack

  return (
    <StageFrame>
      <PipFocusLayout mainTrack={mainTrack} thumbnailTrack={thumbnailTrack} />
    </StageFrame>
  )
}

type PaginationResult = {
  totalPageCount: number
  currentPage: number
  nextPage: () => void
  prevPage: () => void
}

/**
 * The pagination floats over the bottom of the stage rather than below it, so
 * the tiles keep the whole height of a small window. It shows while the pointer
 * is over the stage, or while one of its buttons has keyboard focus.
 */
const PaginatedStage = ({
  pagination,
  children,
}: {
  pagination: PaginationResult
  children: React.ReactNode
}) => (
  <StageWrapper className="group">
    <StageFrame>{children}</StageFrame>
    <PaginationReveal>
      <PaginationControl {...pagination} />
    </PaginationReveal>
  </StageWrapper>
)

const StageWrapper = styled('div', {
  base: {
    position: 'relative',
    display: 'flex',
    flexDirection: 'column',
    minWidth: 0,
    minHeight: 0,
  },
})

const PaginationReveal = styled('div', {
  base: {
    opacity: 0,
    transition: 'opacity 0.15s ease-in-out',
    _groupHover: {
      opacity: 1,
    },
    '.group:has(:focus-visible) &': {
      opacity: 1,
    },
  },
})
