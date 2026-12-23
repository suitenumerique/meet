import type { TrackReferenceOrPlaceholder } from '@livekit/components-core'
import { useState } from 'react'
import { useVisualStableUpdate } from './useVisualStableUpdate'

/**
 * LiveKit's `usePagination`, vendored because it calls LiveKit's own
 * `useVisualStableUpdate` and gives no way to use ours instead.
 * @example
 * ```tsx
 * const tracks = useTracks();
 * const pagination = usePagination(4, tracks);
 *
 * <TrackLoop tracks={pagination.tracks} />
 * ```
 */
export function usePagination(
  itemPerPage: number,
  trackReferences: TrackReferenceOrPlaceholder[]
) {
  const [currentPage, setCurrentPage] = useState(1)
  const totalPageCount = Math.max(
    Math.ceil(trackReferences.length / itemPerPage),
    1
  )
  if (currentPage > totalPageCount) {
    setCurrentPage(totalPageCount)
  }
  const lastItemIndex = currentPage * itemPerPage
  const firstItemIndex = lastItemIndex - itemPerPage

  const setPage = (page: number) =>
    setCurrentPage(Math.min(Math.max(page, 1), totalPageCount))
  const changePage = (step: number) =>
    setCurrentPage((page) => Math.min(Math.max(page + step, 1), totalPageCount))

  const tracks = useVisualStableUpdate(trackReferences, itemPerPage).slice(
    firstItemIndex,
    lastItemIndex
  )

  return {
    totalPageCount,
    nextPage: () => changePage(1),
    prevPage: () => changePage(-1),
    setPage,
    firstItemIndex,
    lastItemIndex,
    tracks,
    currentPage,
  }
}
