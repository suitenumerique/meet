import {
  getTrackReferenceId,
  log,
  updatePages,
  type TrackReferenceOrPlaceholder,
} from '@livekit/components-core'

// LiveKit's track reference id changes when a placeholder gets its track;
// this key doesn't, so turning a camera on is not seen as a new tile.
export const keyOf = (tile: TrackReferenceOrPlaceholder) =>
  `${tile.participant.identity}_${tile.source}`

/**
 * Brings the `previous` order up to date with `tracks`, before `updatePages`
 * moves anything: each tile is replaced by its current version, and new tiles
 * take the slots of the ones that are gone, or go at the end. Gone tiles left
 * without a successor stay, so that `updatePages` gives their slot away before
 * removing them.
 *
 * `updatePages` only recognises a tile across renders when its LiveKit id is
 * unchanged or when a placeholder got its track. A camera that is unpublished
 * (the tile is a placeholder again) or republished under a new sid is, for
 * it, a tile that left and another one that arrived, and arrivals go at the
 * end of its list: tiles that had no reason to move then shift, or trade
 * places. The same happens when a tile really leaves while another arrives,
 * as when the pin changes in the focus layout.
 *
 * Given a list that already holds every one of `tracks`, it has nothing to
 * add: only tiles to swap between pages, and gone ones to remove.
 */
const refresh = (
  previous: TrackReferenceOrPlaceholder[],
  tracks: TrackReferenceOrPlaceholder[]
) => {
  const unclaimed = new Set(tracks)
  const claim = (
    id: (tile: TrackReferenceOrPlaceholder) => string,
    slots: (TrackReferenceOrPlaceholder | undefined)[]
  ) => {
    // A queue per id: a participant may publish several tracks of a source.
    const candidates = new Map<string, TrackReferenceOrPlaceholder[]>()
    for (const tile of unclaimed) {
      const queue = candidates.get(id(tile))
      if (queue) queue.push(tile)
      else candidates.set(id(tile), [tile])
    }
    return slots.map((slot, index) => {
      if (slot) return slot
      const current = candidates.get(id(previous[index]))?.shift()
      if (current) unclaimed.delete(current)
      return current
    })
  }
  // Exact matches first, so that a track is never taken for another one.
  const exact = claim(
    getTrackReferenceId,
    previous.map(() => undefined)
  )
  const refreshed = claim(keyOf, exact)

  // New tiles fill the slots left free, in order, before going at the end.
  const incoming = [...unclaimed]
  const filled = refreshed.map(
    (tile, index) => tile ?? incoming.shift() ?? previous[index]
  )
  return [...filled, ...incoming]
}

/**
 * LiveKit's `updatePages`, on a `previous` order that is refreshed first, see
 * `refresh`: applies the `sorted` order to `previous` with as few moves as
 * possible, so that tiles don't jump around.
 */
export function updateTilePages(
  previous: TrackReferenceOrPlaceholder[],
  sorted: TrackReferenceOrPlaceholder[],
  maxItemsOnPage: number
): TrackReferenceOrPlaceholder[] {
  try {
    return updatePages(refresh(previous, sorted), sorted, maxItemsOnPage)
  } catch (error) {
    log.error('Error while running updatePages(): ', error)
    return sorted
  }
}
