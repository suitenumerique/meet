import { ReactNode } from 'react'
import { css } from '@/styled-system/css'
import { A, type AProps } from './A'
import { Icon } from './Icon'

// An underline is not drawn under an image, only under characters. So the
// icon is laid over an em space, which is as wide as the icon and gets the
// underline of the link, whatever its thickness or its offset.
const iconSlot = css({
  position: 'relative',
  whiteSpace: 'pre',
})

const icon = css({
  position: 'absolute',
  inset: 0,
  margin: 'auto',
})

export type ExternalLinkProps = Omit<AProps, 'children' | 'target' | 'rel'> & {
  children: ReactNode
  /** For the rare link whose context already tells it leaves the app. */
  hideIcon?: boolean
}

/**
 * Link to another website. It opens in a new tab, without giving the opened
 * page access to this one, and ends with an icon telling so.
 *
 * The icon is part of the link: it follows the size and the color of its
 * text, and is underlined with it. A non-breaking space keeps it on the line
 * of the last word.
 */
export const ExternalLink = ({
  children,
  hideIcon = false,
  ...props
}: ExternalLinkProps) => (
  <A {...props} target="_blank" rel="noopener noreferrer">
    {children}
    {!hideIcon && (
      <>
        {' '}
        <span className={iconSlot}>
          {' '}
          <Icon
            name="external-link"
            className={icon}
            style={{ width: '1em', height: '1em' }}
          />
        </span>
      </>
    )}
  </A>
)
