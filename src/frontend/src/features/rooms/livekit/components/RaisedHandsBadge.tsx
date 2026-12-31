import { useTranslation } from 'react-i18next'
import { Button as RACButton } from 'react-aria-components'
import { RoomEvent } from 'livekit-client'
import {
  useRemoteParticipants,
  useRoomContext,
} from '@livekit/components-react'
import { css } from '@/styled-system/css'
import { Icon } from '@/primitives'
import { useSidePanel } from '../hooks/useSidePanel'

/**
 * Tells, in the top bar, that hands are raised: the name of who raised theirs
 * when there is only one, how many are raised otherwise. Pressing it opens the
 * list of participants, where hands are listed in the order they were raised.
 */
export const RaisedHandsBadge = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'participants' })
  const room = useRoomContext()
  const { isParticipantsOpen, toggleParticipants } = useSidePanel()

  // Also re-renders when the local participant raises their hand: see the
  // note in ParticipantsList.
  const remoteParticipants = useRemoteParticipants({
    updateOnlyOn: [
      RoomEvent.ParticipantNameChanged,
      RoomEvent.ParticipantAttributesChanged,
    ],
  })

  const raised = [room.localParticipant, ...remoteParticipants]
    .filter((participant) => !!participant.attributes.handRaisedAt)
    .sort((a, b) => {
      const raisedAtA = Date.parse(a.attributes.handRaisedAt!)
      const raisedAtB = Date.parse(b.attributes.handRaisedAt!)
      return (
        (Number.isNaN(raisedAtA) ? Infinity : raisedAtA) -
        (Number.isNaN(raisedAtB) ? Infinity : raisedAtB)
      )
    })

  if (!raised.length) return null

  const [first] = raised
  const label =
    raised.length === 1
      ? first.isLocal
        ? t('you')
        : first.name || t('unknown')
      : t('raisedHandsBadge.count', { count: raised.length })

  return (
    <RACButton
      aria-label={t('raisedHandsBadge.ariaLabel', { label })}
      onPress={() => {
        if (!isParticipantsOpen) toggleParticipants()
      }}
      className={css({
        display: 'flex',
        alignItems: 'center',
        gap: '3xs',
        maxWidth: '16rem',
        paddingY: '3px',
        paddingLeft: '3px',
        paddingRight: '7px',
        // The shape of the badge of a recording, in the yellow of a raised
        // hand on a tile, with a darker border.
        backgroundColor: '#fde047',
        border: '1px solid',
        borderColor: 'yellow.400',
        color: 'black',
        borderRadius: '4px',
        textStyle: 'sm',
        fontWeight: 'medium',
        cursor: 'pointer',
        '&[data-hovered]': { backgroundColor: '#facc15' },
        '&[data-focus-visible]': {
          outline: '2px solid white!',
          outlineOffset: '2px!',
        },
      })}
    >
      <Icon name="hand" size={20} />
      <span
        className={css({
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        })}
      >
        {label}
      </span>
    </RACButton>
  )
}
