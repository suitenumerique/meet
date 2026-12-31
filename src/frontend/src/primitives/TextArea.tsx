import { TextArea as RACTextArea } from 'react-aria-components'
import { styled } from '@/styled-system/jsx'

/**
 * Styled RAC TextArea.
 */
export const TextArea = styled(RACTextArea, {
  base: {
    width: 'full',
    paddingY: '3xs',
    paddingX: 'xs',
    // Without a fill, the border is all that shows the field: it takes the
    // strongest neutral border, 3:1 at least on the surfaces (WCAG 1.4.11).
    border: '1px solid',
    borderColor: 'border.semantic.neutral.primary',
    color: 'content.semantic.neutral.primary',
    borderRadius: 4,
    // The field of the UI kit: its border thickens on hover, with a ring of
    // the same color, and turns to the brand color when focused.
    boxShadow: '0 0 0 0 {colors.border.semantic.neutral.primary}',
    transition: 'border-color 250ms ease-out, box-shadow 250ms ease-out',
    '&[data-hovered]:not([data-focused])': {
      boxShadow: '0 0 0 1px {colors.border.semantic.neutral.primary}',
    },
    '&[data-focused]': {
      borderColor: 'border.semantic.brand.primary',
      boxShadow: '0 0 0 1px {colors.border.semantic.brand.primary}',
      outline: 'none!',
    },
  },
  variants: {
    placeholderStyle: {
      strong: {
        _placeholder: {
          color: 'black',
        },
      },
    },
    fieldSizing: {
      content: {
        fieldSizing: 'content',
      },
    },
  },
})
