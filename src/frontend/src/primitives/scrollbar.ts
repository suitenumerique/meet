import { css } from '@/styled-system/css'

/**
 * The scrollbar of the app: thin and gray, without track, displayed as long
 * as the element is scrollable, where the system one would hide when idle.
 * Its grays are border tokens, which follow `data-theme`.
 *
 * To set on any element which scrolls:
 *
 *   <div className={cx(scrollbar, css({ overflowY: 'auto' }))} />
 */
export const scrollbar = css({
  '&::-webkit-scrollbar': {
    width: '8px',
  },
  '&::-webkit-scrollbar-track': {
    backgroundColor: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    backgroundColor: 'border.semantic.neutral.secondary',
    borderRadius: '4px',
  },
  '&::-webkit-scrollbar-thumb:hover': {
    backgroundColor: 'border.semantic.neutral.primary',
  },
  // Firefox has no scrollbar pseudo-elements
  '@supports not selector(::-webkit-scrollbar)': {
    scrollbarWidth: 'thin',
    scrollbarColor: '{colors.border.semantic.neutral.secondary} transparent',
  },
})
