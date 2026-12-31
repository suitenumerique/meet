import { LocalAudioTrack } from 'livekit-client'
import { useTrackVolume } from '@livekit/components-react'
import { useTranslation } from 'react-i18next'
import { styled } from '@/styled-system/jsx'
import { Text, Icon } from '@/primitives'
import { useIsTrackMuted } from '../../../hooks/useIsTrackMuted'

const StyledContainer = styled('div', {
  base: {
    display: 'flex',
    alignItems: 'center',
    gap: '0.75rem',
    padding: '0.75rem 0.25rem',
    marginTop: '0.5rem',
    // longhands, so that the color below is not reset by a shorthand
    borderTopWidth: '1px',
    borderTopStyle: 'solid',
    minHeight: '2.5rem',
  },
  variants: {
    theme: {
      light: {
        borderTopColor: 'gray.100',
        color: 'gray.600',
      },
      dark: {
        borderTopColor: 'gray.550',
        color: 'rgba(255 255 255 / 0.7)',
      },
    },
  },
})

const StyledGaugeContainer = styled('div', {
  base: {
    flexGrow: 1,
    height: '0.375rem',
    borderRadius: '0.1875rem',
    overflow: 'hidden',
  },
  variants: {
    theme: {
      light: {
        backgroundColor: 'gray.100',
      },
      dark: {
        backgroundColor: 'rgba(255 255 255 / 0.25)',
      },
    },
  },
})

const StyledGauge = styled('div', {
  base: {
    width: '100%',
    height: '100%',
    borderRadius: 'inherit',
    transformOrigin: 'left center',
    transform: 'scaleX(0)',
    transition: 'transform 0.06s linear',
  },
  variants: {
    theme: {
      light: {
        backgroundColor: 'brand.500',
      },
      dark: {
        backgroundColor: 'gray.150',
      },
    },
  },
})

type Theme = 'light' | 'dark'

type AudioLevelGaugeProps = {
  track?: LocalAudioTrack
  variant?: Theme
}

const LevelBar = ({
  track,
  theme,
}: {
  track: LocalAudioTrack
  theme: Theme
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })
  const volume = useTrackVolume(track, {
    fftSize: 256,
    smoothingTimeConstant: 0.7,
  })
  const level = Math.min(1, volume)

  return (
    <>
      <Icon name="mic" size="sm" />
      <StyledGaugeContainer
        theme={theme}
        role="img"
        aria-label={t('audioinput.level')}
      >
        <StyledGauge theme={theme} style={{ transform: `scaleX(${level})` }} />
      </StyledGaugeContainer>
    </>
  )
}

export const AudioLevelGauge = ({
  track,
  variant = 'light',
}: AudioLevelGaugeProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })
  const isMuted = useIsTrackMuted(track)
  const showMutedHint = !track || isMuted

  return (
    <StyledContainer theme={variant}>
      {showMutedHint ? (
        <>
          <Icon name="mic-off" size="sm" />
          <Text variant="bodyXsMedium">{t('audioinput.muteTest')}</Text>
        </>
      ) : (
        <LevelBar
          key={track.mediaStreamTrack?.id}
          track={track}
          theme={variant}
        />
      )}
    </StyledContainer>
  )
}
