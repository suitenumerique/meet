import { useState } from 'react'

/**
 * Cuts `items` into pages and keeps track of the one on display.
 *
 * Unlike LiveKit's `usePagination`, it leaves the order of the items alone,
 * so the caller decides it.
 */
export function usePages<T>(items: T[], itemsPerPage: number) {
  const [currentPage, setCurrentPage] = useState(1)
  const totalPageCount = Math.max(Math.ceil(items.length / itemsPerPage), 1)
  // The list shrank under the current page: come back to the last one.
  if (currentPage > totalPageCount) {
    setCurrentPage(totalPageCount)
  }

  const changePage = (step: number) =>
    setCurrentPage((page) => Math.min(Math.max(page + step, 1), totalPageCount))
  const firstItemIndex = (currentPage - 1) * itemsPerPage

  return {
    items: items.slice(firstItemIndex, firstItemIndex + itemsPerPage),
    totalPageCount,
    currentPage,
    nextPage: () => changePage(1),
    prevPage: () => changePage(-1),
  }
}
