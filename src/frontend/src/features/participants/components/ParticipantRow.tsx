import { css } from '@/styled-system/css'

import { HStack, VStack } from '@/styled-system/jsx'
import { Text } from '@/primitives/Text'
import { useTranslation } from 'react-i18next'
import { Avatar } from '@/components/Avatar'
import { getParticipantColor } from '@/features/rooms/utils/getParticipantColor'
import {
  getParticipantIsRoomAdmin,
  getParticipantIsRoomOwner,
  getParticipantIsRoomMember,
} from '@/features/rooms/utils/getParticipantIsRoomAdminOrOwner'
import { type LocalParticipant, type Participant, Track } from 'livekit-client'
import { isLocal } from '@/utils/livekit'
import {
  useIsSpeaking,
  useParticipantAttribute,
  useTrackMutedIndicator,
} from '@livekit/components-react'
import Source = Track.Source
import { Button, Icon } from '@/primitives'
import { useCanMute } from '@/features/rooms/livekit/hooks/useCanMute'
import { ParticipantMenuButton } from './menu/ParticipantMenuButton'
import { PinBadge } from './PinBadge'
import { UnauthenticatedBadge } from './UnauthenticatedBadge'
import { openMuteDialog } from '@/stores/muteDialog'
import { ParticipantName } from './ParticipantName'

type MicIndicatorProps = {
  participant: Participant
}

const MicIndicator = ({ participant }: MicIndicatorProps) => {
  const { t } = useTranslation('rooms')
  const { isMuted } = useTrackMutedIndicator({
    participant: participant,
    source: Source.Microphone,
  })

  const canMute = useCanMute(participant)
  const isSpeaking = useIsSpeaking(participant)
  const name = participant.name || participant.identity

  const label = isLocal(participant)
    ? t('participants.muteYourself')
    : t('participants.muteParticipant', {
        name,
      })

  return (
    <Button
      square
      variant="greyscale"
      size="sm"
      tooltip={label}
      aria-label={label}
      isDisabled={isMuted || !canMute}
      onPress={async () =>
        !isMuted && isLocal(participant)
          ? await (participant as LocalParticipant)?.setMicrophoneEnabled(false)
          : openMuteDialog(participant)
      }
      data-attr="participants-mute"
    >
      {isMuted ? (
        <Icon name="mic-off-filled" style={{ color: 'gray' }} />
      ) : (
        <Icon
          name="mic-filled"
          className={css({
            // brand.350, the ring around the tile of a speaker, is made for
            // the dark room: on the white panel it is 2.68:1, brand.550 5.35:1
            color: isSpeaking ? 'brand.550' : 'gray.900',
            transition: 'color 200ms',
            animation: isSpeaking
              ? 'pulse_background 800ms infinite'
              : undefined,
          })}
        />
      )}
    </Button>
  )
}

type ParticipantListItemProps = {
  participant: Participant
}

export const ParticipantRow = ({ participant }: ParticipantListItemProps) => {
  const { t } = useTranslation('rooms')
  const name = participant.name || participant.identity
  const isSpeaker =
    useParticipantAttribute('is_speaker', { participant }) === 'true'

  const roleLabels = [
    getParticipantIsRoomOwner(participant) && t('participants.host'),
    getParticipantIsRoomAdmin(participant) && t('participants.cohost'),
    getParticipantIsRoomMember(participant) && t('participants.member'),
    isSpeaker && t('participants.speaker'),
  ].filter(Boolean)

  // Someone with no role in the room is a visitor, signed in or not, until
  // they are given one.
  if (!roleLabels.length) {
    roleLabels.push(t('participants.visitor'))
  }

  return (
    <HStack
      role="listitem"
      justify="space-between"
      id={participant.identity}
      className={css({
        padding: '0.25rem 0',
        width: 'full',
      })}
    >
      <HStack flex="1" minW="0">
        <div className={css({ position: 'relative', flexShrink: 0 })}>
          <Avatar name={name} bgColor={getParticipantColor(participant)} />
          <PinBadge participant={participant} />
          <UnauthenticatedBadge participant={participant} />
        </div>
        <VStack gap={0} alignItems="start" minW="0" flex="1">
          <ParticipantName
            displayedName={name}
            isLocal={isLocal(participant)}
          />
          <Text variant="xsNote">{roleLabels.join(' · ')}</Text>
        </VStack>
      </HStack>
      <HStack flexShrink={0}>
        <MicIndicator participant={participant} />
        <ParticipantMenuButton participant={participant} />
      </HStack>
    </HStack>
  )
}
