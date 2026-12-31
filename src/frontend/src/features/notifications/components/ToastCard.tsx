import {
  forwardRef,
  type ComponentProps,
  type HTMLAttributes,
  type ReactNode,
} from 'react'
import { Button as RACButton } from 'react-aria-components'
import { css, cva, cx, type RecipeVariantProps } from '@/styled-system/css'
import { Icon } from '@/primitives/Icon'

/**
 * A notification, laid out as the toast of the UI kit:
 *
 *   [media] [icon] [title]                [actions] [close]
 *                  message
 *
 * Notifications share one surface. Only the ones reporting a problem stand
 * out, with the `warning` and `error` palettes of the UI kit. The room is
 * dark, so are its notifications: the palettes resolve to their dark values
 * through `data-theme`.
 */
const toastCard = cva({
  base: {
    // position in the stack of notifications
    margin: 'xs',
    marginLeft: 'auto',
    // one width for every notification
    width: 'min(26rem, calc(100vw - 2rem))',
    '&[data-entering]': { animation: 'fade 200ms' },
    '&[data-exiting]': { animation: 'fade 150ms reverse ease-in' },
    // the toast of the UI kit
    display: 'flex',
    alignItems: 'stretch',
    boxSizing: 'border-box',
    minHeight: '48px',
    overflow: 'hidden',
    borderRadius: '8px',
    // The border is drawn inside the card, under its content: a picture
    // reaching the edges covers it, where a real border would frame it.
    boxShadow:
      'inset 0 0 0 1px var(--toast-border), 0 6px 18px 0 rgba(0, 0, 0, 0.3)',
    fontSize: 'sm',
    fontWeight: 'medium',
    lineHeight: '1.125rem',
    color: 'var(--toast-ink)',
  },
  variants: {
    variant: {
      neutral: {
        backgroundColor: 'background.semantic.neutral.tertiary',
        '--toast-border': '{colors.border.semantic.neutral.tertiary}',
        '--toast-ink': '{colors.content.semantic.neutral.primary}',
        '--toast-action': '{colors.content.semantic.neutral.tertiary}',
        '--toast-action-hover':
          '{colors.background.semantic.neutral.secondary}',
      },
      warning: {
        backgroundColor: 'background.semantic.warning.tertiary',
        '--toast-border': '{colors.border.semantic.warning.tertiary}',
        '--toast-ink': '{colors.content.semantic.warning.primary}',
        '--toast-action': '{colors.content.semantic.warning.tertiary}',
        '--toast-action-hover':
          '{colors.background.semantic.warning.secondary}',
      },
      error: {
        backgroundColor: 'background.semantic.error.tertiary',
        '--toast-border': '{colors.border.semantic.error.tertiary}',
        '--toast-ink': '{colors.content.semantic.error.primary}',
        '--toast-action': '{colors.content.semantic.error.tertiary}',
        '--toast-action-hover': '{colors.background.semantic.error.secondary}',
      },
    },
  },
  defaultVariants: {
    variant: 'neutral',
  },
})

export type ToastVariant = NonNullable<
  RecipeVariantProps<typeof toastCard>
>['variant']

const body = css({
  flex: '1 1 auto',
  minWidth: 0,
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  // 1px more than the 8px of the kit, for the border drawn inside
  padding: '9px',
  textAlign: 'start',
  color: 'inherit',
  font: 'inherit',
})

const iconSlot = css({
  flexShrink: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  '& > svg': {
    width: '24px',
    height: '24px',
  },
})

const content = css({
  flex: '1 1 auto',
  minWidth: 0,
  paddingInline: '4px',
  overflowWrap: 'anywhere',
  textWrap: 'pretty',
})

const actionButton = cva({
  base: {
    flexShrink: 0,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    height: '32px',
    minWidth: '32px',
    paddingInline: '10px',
    border: '1px solid',
    borderRadius: '4px',
    font: 'inherit',
    whiteSpace: 'nowrap',
    cursor: 'pointer',
    transition: 'background 150ms',
    '&[data-focus-visible]': {
      outline: '2px solid!',
      outlineColor: 'var(--toast-ink)!',
      outlineOffset: '2px!',
    },
  },
  variants: {
    emphasis: {
      // the action expected from the notification
      primary: {
        borderColor: 'transparent',
        background: 'brand.550',
        color: 'white',
        '&[data-hovered]': { background: 'brand.650' },
      },
      // any other action: a button one can tell from the message
      secondary: {
        borderColor: 'var(--toast-action)',
        background: 'transparent',
        color: 'var(--toast-ink)',
        '&[data-hovered]': { background: 'var(--toast-action-hover)' },
      },
      // an icon, as the cross closing the notification
      quiet: {
        borderColor: 'transparent',
        background: 'transparent',
        color: 'var(--toast-action)',
        '&[data-hovered]': { background: 'var(--toast-action-hover)' },
      },
    },
  },
  defaultVariants: {
    emphasis: 'secondary',
  },
})

/**
 * An action of a notification: a button of its palette.
 */
export const ToastAction = ({
  className,
  emphasis,
  ...props
}: ComponentProps<typeof RACButton> & {
  emphasis?: 'primary' | 'secondary' | 'quiet'
}) => (
  <RACButton
    className={cx(
      actionButton({ emphasis }),
      typeof className === 'string' ? className : undefined
    )}
    {...props}
  />
)

export type ToastCardProps = {
  variant?: ToastVariant
  /** Icon before the message, 24px, or an avatar. */
  icon?: ReactNode
  /**
   * Where the icon sits next to the text: in the middle of it, or on its
   * first line when the message can be long.
   */
  iconAlign?: 'center' | 'start'
  /** Picture taking the whole height, before the icon. */
  media?: ReactNode
  /** Who or what the notification is about, above its message. */
  title?: ReactNode
  /** The message. */
  children?: ReactNode
  /** `ToastAction` buttons, after the message. */
  actions?: ReactNode
  /** Makes the whole notification a button. Not to mix with `actions`. */
  onPress?: ComponentProps<typeof RACButton>['onPress']
  /** Name of what `onPress` does, for assistive technologies. */
  pressLabel?: string
  /** Props of `useToast`: `toastProps` go on the card itself. */
  contentProps?: HTMLAttributes<HTMLElement>
  titleProps?: HTMLAttributes<HTMLElement>
  /** Shows a close button, when given. */
  closeButtonProps?: ComponentProps<typeof RACButton>
} & Omit<HTMLAttributes<HTMLDivElement>, 'title' | 'children'>

export const ToastCard = forwardRef<HTMLDivElement, ToastCardProps>(
  function ToastCard(
    {
      variant,
      icon,
      iconAlign = 'center',
      media,
      title,
      children,
      actions,
      onPress,
      pressLabel,
      contentProps,
      titleProps,
      closeButtonProps,
      className,
      ...toastProps
    },
    ref
  ) {
    const message = (
      <>
        {media}
        {icon && (
          <span
            className={cx(
              iconSlot,
              iconAlign === 'start' && css({ alignSelf: 'flex-start' })
            )}
            aria-hidden="true"
          >
            {icon}
          </span>
        )}
        <div
          className={cx(
            content,
            // puts the first line of text at the height of a 24px icon
            iconAlign === 'start' && css({ paddingBlock: '3px' })
          )}
          {...contentProps}
        >
          {title && (
            <div
              className={css({ fontWeight: 'bold' })}
              {...(children ? undefined : titleProps)}
            >
              {title}
            </div>
          )}
          {children && <div {...titleProps}>{children}</div>}
        </div>
      </>
    )

    return (
      <div
        ref={ref}
        data-theme="dark"
        className={cx(toastCard({ variant }), className)}
        {...toastProps}
      >
        {onPress ? (
          <RACButton
            className={cx(body, css({ cursor: 'pointer' }))}
            onPress={onPress}
            aria-label={pressLabel}
          >
            {message}
          </RACButton>
        ) : (
          <div className={body}>
            {message}
            {(actions || closeButtonProps) && (
              <div
                className={css({
                  flexShrink: 0,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  marginInlineStart: 'auto',
                })}
              >
                {actions}
                {closeButtonProps && (
                  <ToastAction
                    {...closeButtonProps}
                    emphasis="quiet"
                    className={css({ paddingInline: '0!' })}
                  >
                    <Icon name="x-mark" size={20} />
                  </ToastAction>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    )
  }
)
