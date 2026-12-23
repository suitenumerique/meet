import {
  sortTrackReferences,
  type TrackReferenceOrPlaceholder,
} from '@livekit/components-core'
import { useRef } from 'react'
import { updateTilePages } from '../utils/updateTilePages'

/**
 * LiveKit's `useVisualStableUpdate`, vendored to go through `updateTilePages`,
 * so that the grid and the picture-in-picture keep a tile in its slot in the
 * same cases as the carousel.
 *
 * Keeps the tiles where they are across renders, only moving the ones that
 * the sort sends to another page, such as someone who starts speaking.
 */
export function useVisualStableUpdate(
  trackReferences: TrackReferenceOrPlaceholder[],
  maxItemsOnPage: number
): TrackReferenceOrPlaceholder[] {
  const lastTrackRefs = useRef<TrackReferenceOrPlaceholder[]>([])
  const lastMaxItemsOnPage = useRef(-1)

  const sorted = sortTrackReferences(trackReferences)
  // A new page size is a new layout: start again from the sort.
  lastTrackRefs.current =
    maxItemsOnPage === lastMaxItemsOnPage.current
      ? updateTilePages(lastTrackRefs.current, sorted, maxItemsOnPage)
      : sorted
  lastMaxItemsOnPage.current = maxItemsOnPage

  return lastTrackRefs.current
}
