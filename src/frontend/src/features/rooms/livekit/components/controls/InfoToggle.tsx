import { useTranslation } from 'react-i18next'
import { css } from '@/styled-system/css'
import { ToggleButton, Icon } from '@/primitives'
import { useSidePanel } from '../../hooks/useSidePanel'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'
import type { IconProps } from '@/primitives/Icon'

export const InfoToggle = ({
  onPress,
  iconSize,
  ...props
}: Partial<ToggleButtonProps> & {
  /** Size of the icon, when the button is not one of the control bar. */
  iconSize?: IconProps['size']
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'controls.info' })

  const { isInfoOpen, toggleInfo } = useSidePanel()
  const tooltipLabel = isInfoOpen ? 'open' : 'closed'

  return (
    <div
      className={css({
        position: 'relative',
        display: 'inline-block',
      })}
    >
      <ToggleButton
        square
        variant="primaryTextDark"
        aria-label={t(tooltipLabel)}
        tooltip={t(tooltipLabel)}
        isSelected={isInfoOpen}
        aria-expanded={isInfoOpen}
        onPress={(e) => {
          toggleInfo()
          onPress?.(e)
        }}
        data-attr={`controls-info-${tooltipLabel}`}
        {...props}
      >
        <Icon name={isInfoOpen ? 'info-filled' : 'info'} size={iconSize} />
      </ToggleButton>
    </div>
  )
}
