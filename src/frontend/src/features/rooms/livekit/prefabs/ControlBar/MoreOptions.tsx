import { css } from '@/styled-system/css'
import { ChatToggle } from '../../components/controls/ChatToggle'
import { ParticipantsToggle } from '../../components/controls/ParticipantsToggle'
import { ToolsToggle } from '../../components/controls/ToolsToggle'
import { InfoToggle } from '../../components/controls/InfoToggle'
import { AdminToggle } from '../../components/AdminToggle'
import { useSize } from '../../hooks/useResizeObserver'
import { useState, RefObject, useEffect } from 'react'
import { Dialog, DialogTrigger, Popover } from 'react-aria-components'
import { Button } from '@/primitives'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'
import { RiArrowDownSLine, RiArrowUpSLine } from '@remixicon/react'
import { useTranslation } from 'react-i18next'
import { useConfig } from '@/api/useConfig'
import { useAppParticipantCounts } from '@/features/apps/hooks/useAppParticipantCounts'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'

const CONTROL_BAR_BREAKPOINT_WIDE = 1100
const CONTROL_BAR_BREAKPOINT_NARROW = 1050
// About the width of one AppsControlButtons button and its gap in the centre
// region, which grows with its count's digits: some 85px for one, 105px for
// three. The breakpoints sit clear enough of the bar's width to absorb that.
const APP_BUTTON_WIDTH = 90

const NavigationControls = ({
  onPress,
  tooltipType = 'instant',
}: Partial<ToggleButtonProps>) => (
  <>
    <InfoToggle onPress={onPress} tooltipType={tooltipType} />
    <ChatToggle onPress={onPress} tooltipType={tooltipType} />
    <ParticipantsToggle onPress={onPress} tooltipType={tooltipType} />
    <ToolsToggle onPress={onPress} tooltipType={tooltipType} />
    <AdminToggle onPress={onPress} tooltipType={tooltipType} />
  </>
)

export const LateralMenu = () => {
  const { t } = useTranslation('rooms')
  const [isOpen, setIsOpen] = useState(false)

  const handlePress = () => setIsOpen(!isOpen)
  const handleClose = () => setIsOpen(false)

  return (
    <DialogTrigger isOpen={isOpen} onOpenChange={setIsOpen}>
      <Button
        id="controlbar-more-options-trigger"
        square
        variant="secondaryDark"
        aria-label={t('controls.moreOptions')}
        tooltip={t('controls.moreOptions')}
        onPress={handlePress}
      >
        {isOpen ? <RiArrowDownSLine /> : <RiArrowUpSLine />}
      </Button>
      <Popover>
        <Dialog
          className={css({
            width: '65px',
            backgroundColor: 'primaryDark.50',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            borderRadius: '4px',
            paddingTop: '10px',
            gap: '0.5rem',
          })}
        >
          <NavigationControls onPress={handleClose} tooltipType="delayed" />
        </Dialog>
      </Popover>
    </DialogTrigger>
  )
}
interface BreakpointObserverProps {
  containerRef: RefObject<HTMLDivElement>
  onWideChange: (isWide: boolean | null) => void
  extraWidth: number
}

const BreakpointObserver = ({
  containerRef,
  onWideChange,
  extraWidth,
}: BreakpointObserverProps) => {
  const { width } = useSize(containerRef)
  const [isWide, setIsWide] = useState<boolean | null>(null)

  useEffect(() => {
    if (!width) {
      return
    }
    if (width > CONTROL_BAR_BREAKPOINT_WIDE + extraWidth) {
      setIsWide(true)
    } else if (width <= CONTROL_BAR_BREAKPOINT_NARROW + extraWidth) {
      setIsWide(false)
    } else {
      setIsWide((prev) => (prev === null ? false : prev))
    }
  }, [width, extraWidth])

  useEffect(() => {
    onWideChange(isWide)
  }, [isWide, onWideChange])

  return null
}

export const MoreOptions = ({
  parentElement,
}: {
  parentElement: RefObject<HTMLDivElement>
}) => {
  const [isWide, setIsWide] = useState<boolean | null>(null)
  // Each app other people have open adds a button to the centre region, none
  // for the one this participant has open: collapse sooner.
  const { data } = useConfig()
  const counts = useAppParticipantCounts()
  const localApp = useLocalApp()
  const appButtons =
    data?.apps?.filter((app) => counts.get(app.id) && app.id !== localApp?.id)
      .length ?? 0

  return (
    <div
      className={css({
        display: 'flex',
        justifyContent: 'flex-end',
        flex: '1 1 33%',
        alignItems: 'center',
        gap: '0.5rem',
        paddingRight: '0.25rem',
      })}
    >
      <BreakpointObserver
        containerRef={parentElement}
        onWideChange={setIsWide}
        extraWidth={appButtons * APP_BUTTON_WIDTH}
      />
      {isWide !== null && (isWide ? <NavigationControls /> : <LateralMenu />)}
    </div>
  )
}
