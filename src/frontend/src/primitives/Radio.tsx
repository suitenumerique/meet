import { useId } from 'react'
import {
  type RadioButtonProps as RACRadioButtonProps,
  type RadioFieldProps as RACRadioFieldProps,
  RadioButton as RACRadioButton,
  RadioField as RACRadioField,
} from 'react-aria-components'
import { styled } from '@/styled-system/jsx'
import { type StyledVariantProps } from '@/styled-system/types'

// styled taken from example at https://react-spectrum.adobe.com/react-aria/Checkbox.html and changed for round radios
const StyledRadio = styled(RACRadioButton, {
  base: {
    display: 'flex',
    // anchor the visually hidden input, so it scrolls with the radio
    position: 'relative',
    alignItems: 'center',
    gap: '2xs',
    forcedColorAdjust: 'none',
    width: 'fit-content',
    cursor: 'pointer',
    '&[data-disabled]': {
      cursor: 'default',
    },
    '& .mt-Radio': {
      borderRadius: 'full',
      flexShrink: 0,
      width: '1.125rem',
      height: '1.125rem',
      border: '1px solid {colors.border.semantic.neutral.primary}',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      transition: 'all 200ms',
    },
    '& .mt-Radio-check': {
      width: '0.5rem',
      height: '0.5rem',
      borderRadius: 'full',
      backgroundColor: 'transparent',
      transition: 'all 200ms',
    },
    '&[data-pressed] .mt-Radio': {
      borderColor: 'background.semantic.brand.primary-hover',
    },
    '&[data-focus-visible] .mt-Radio': {
      outline: '2px solid!',
      outlineColor: 'focusRing!',
      outlineOffset: '2px!',
    },
    '&[data-selected] .mt-Radio': {
      borderColor: 'border.semantic.brand.primary',
    },
    '&[data-selected] .mt-Radio-check': {
      backgroundColor: 'background.semantic.brand.primary',
    },
    '&[data-selected][data-pressed] .mt-Radio-check': {
      backgroundColor: 'background.semantic.brand.primary-hover',
    },
  },
  variants: {
    size: {
      sm: {
        base: {},
        '& .radio': {
          width: '1.125rem',
          height: '1.125rem',
        },
        '& svg': {
          width: '0.625rem',
          height: '0.625rem',
        },
      },
    },
    alignment: {
      top: {
        alignItems: 'start',
        '& .mt-Radio': {
          marginTop: '3px',
        },
      },
    },
  },
})

export type RadioProps = StyledVariantProps<typeof StyledRadio> &
  Omit<RACRadioFieldProps, 'children' | 'className' | 'style' | 'render'> &
  Pick<RACRadioButtonProps, 'children' | 'className' | 'style'>

/**
 * Styled radio button.
 *
 * Used internally by RadioGroups in Fields.
 *
 * Follows the React Aria anatomy: a RadioField holding a RadioButton, which
 * renders the label and its visually hidden input.
 */
export const Radio = ({
  children,
  className,
  style,
  size,
  alignment,
  id,
  ...props
}: RadioProps) => {
  const generatedId = useId()
  const inputId = id ?? generatedId
  return (
    // RadioField gives the id to the input, not to its own element
    <RACRadioField {...props} id={inputId}>
      <StyledRadio
        className={className}
        style={style}
        size={size}
        alignment={alignment}
        // React Aria nests the input in the label without a `for` attribute,
        // add it so the association is explicit as well (RGAA 11.1)
        render={(labelProps) => <label {...labelProps} htmlFor={inputId} />}
      >
        {(renderProps) => (
          <>
            <div className="mt-Radio" aria-hidden="true">
              <div className="mt-Radio-check" />
            </div>
            {typeof children === 'function' ? children(renderProps) : children}
          </>
        )}
      </StyledRadio>
    </RACRadioField>
  )
}
