import { useTranslation } from 'react-i18next'
import { RiEdit2Line } from '@remixicon/react'
import { useSnapshot } from 'valtio'
import { ToggleButton } from '@/primitives'
import { annotationsStore, toggleAnnotationMode } from '@/stores/annotations'

interface ScreenShareAnnotateButtonProps {
  trackSid?: string
}

export const ScreenShareAnnotateButton = ({
  trackSid,
}: ScreenShareAnnotateButtonProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'screenShareAnnotations' })
  const snap = useSnapshot(annotationsStore)

  if (!trackSid || !snap.canAnnotate) return null

  const isSelected = snap.activeTrackSid === trackSid
  const label = isSelected ? t('stopAnnotating') : t('startAnnotating')

  return (
    <ToggleButton
      size="sm"
      variant="primaryTextDark"
      square
      isSelected={isSelected}
      aria-label={label}
      tooltip={label}
      onPress={() => toggleAnnotationMode(trackSid)}
      data-attr={`screenshare-annotate-${isSelected ? 'active' : 'inactive'}`}
    >
      <RiEdit2Line size={20} />
    </ToggleButton>
  )
}
