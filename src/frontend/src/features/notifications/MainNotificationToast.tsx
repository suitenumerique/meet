import { useCallback, useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import { Participant, RemoteParticipant, RoomEvent } from 'livekit-client'
import {
  type ReceivedChatMessage,
  isMobileBrowser,
} from '@livekit/components-core'
import { useTranslation } from 'react-i18next'
import { NotificationType } from './NotificationType'
import { NotificationDuration } from './NotificationDuration'
import type { NotificationPayload } from './NotificationPayload'
import { senderRulesFor, subscribeToNotifications } from './notificationSender'
import { useNotificationSound } from '@/features/notifications/hooks/useSoundNotification'
import { toastQueue } from './components/ToastProvider'
import { layoutStore } from '@/stores/layout'
import { PanelId } from '@/features/rooms/livekit/hooks/useSidePanel'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { Emoji } from '@/features/reactions/types'
import { useReactions } from '@/features/reactions/hooks/useReactions'
import { NotificationProvider } from './NotificationProvider'
import { useConfig } from '@/api/useConfig'
import { useParams } from 'wouter'
import { getRoomData } from '@/features/rooms/livekit/hooks/useRoomData'
import { SPEAKER_ATTRIBUTE } from '@/features/participants/api/updateParticipantSpeaker'
import { useHasLockedSource } from '@/features/rooms/livekit/hooks/useRoomPublishSources'
import { useMyBreakoutRoom } from '@/features/breakout/hooks/useMyBreakoutRoom'
import { isToEveryRoom } from '@/features/breakout/utils/split'

const SENT_BY_BROWSERS = new Set<NotificationType>([
  NotificationType.TranscriptionRequested,
  NotificationType.ScreenRecordingRequested,
  NotificationType.TranscriptionStarted,
  NotificationType.TranscriptionStopped,
  NotificationType.ScreenRecordingStarted,
  NotificationType.ScreenRecordingStopped,
])

export const MainNotificationToast = () => {
  const room = useRoomContext()
  const { data } = useConfig()
  const { roomId } = useParams()
  const { triggerNotificationSound } = useNotificationSound()
  const { t } = useTranslation('notifications')
  const announce = useScreenReaderAnnounce()

  const { appendReaction } = useReactions()
  const { isInMyBreakoutRoom, isSplit } = useMyBreakoutRoom()
  const hasLockedSource = useHasLockedSource()

  useEffect(() => {
    const handleChatMessage = (
      chatMessage: ReceivedChatMessage,
      participant?: Participant | undefined
    ) => {
      // In a split, a message from another room never toasts, unless a host
      // sent it to every room.
      if (!participant || participant.isLocal) return
      if (
        !isInMyBreakoutRoom(participant.identity) &&
        !isToEveryRoom(chatMessage)
      )
        return
      triggerNotificationSound(NotificationType.MessageReceived)
      toastQueue.add(
        {
          participant: participant,
          message: chatMessage.message,
          type: NotificationType.MessageReceived,
        },
        { timeout: NotificationDuration.MESSAGE }
      )
      if (layoutStore.activePanelId !== PanelId.CHAT) {
        announce(
          t('chatMessageReceived', {
            name: participant.name || t('defaultName'),
            message: chatMessage.message,
          }),
          'polite'
        )
      }
    }
    room.on(RoomEvent.ChatMessage, handleChatMessage)
    return () => {
      room.off(RoomEvent.ChatMessage, handleChatMessage)
    }
  }, [room, triggerNotificationSound, announce, t, isInMyBreakoutRoom])

  const handleEmoji = useCallback(
    (emoji: string, participant: Participant) => {
      if (!emoji || !Object.values(Emoji).includes(emoji as Emoji)) return
      appendReaction(emoji as Emoji, participant)
    },
    [appendReaction]
  )

  // Read when a message arrives: the room's settings change during a meeting.
  const getSenderRules = useCallback(
    () => senderRulesFor(data, getRoomData(roomId)),
    [data, roomId]
  )

  useEffect(() => {
    const handleNotification = (
      notification: NotificationPayload,
      participant?: RemoteParticipant
    ) => {
      // In a split, a notice from another room never shows. A change to the
      // receiver's own rights does, whoever made it.
      const isFromAnotherRoom =
        !!participant && !isInMyBreakoutRoom(participant.identity)
      const isAboutMyRights =
        notification.type === NotificationType.PermissionsRemoved
      if (isFromAnotherRoom && !isAboutMyRights) return
      // In a split, a browser's notice from a sender not yet known, or already
      // gone, may come from another room: LiveKit passes no identity then, so a
      // room-mate's is dropped too. The backend's own notices carry no sender.
      if (!participant && isSplit && SENT_BY_BROWSERS.has(notification.type))
        return

      switch (notification.type) {
        case NotificationType.ParticipantMuted:
          if (participant) {
            toastQueue.add(
              {
                participant,
                type: NotificationType.ParticipantMuted,
              },
              { timeout: NotificationDuration.ALERT }
            )
          }

          break
        case NotificationType.ReactionReceived:
          if (notification.data?.emoji && participant)
            handleEmoji(notification.data.emoji, participant)
          break
        case NotificationType.TranscriptionStarted:
        case NotificationType.TranscriptionStopped:
        case NotificationType.ScreenRecordingStarted:
        case NotificationType.ScreenRecordingStopped:
        case NotificationType.TranscriptionLimitReached:
        case NotificationType.ScreenRecordingLimitReached:
        case NotificationType.TranscriptionInterrupted:
        case NotificationType.ScreenRecordingInterrupted:
        case NotificationType.TranscriptionFailed:
        case NotificationType.ScreenRecordingFailed:
        case NotificationType.TranscriptionAborted:
        case NotificationType.ScreenRecordingAborted:
          toastQueue.add(
            {
              participant,
              type: notification.type,
            },
            { timeout: NotificationDuration.ALERT }
          )
          break
        case NotificationType.TranscriptionRequested:
        case NotificationType.ScreenRecordingRequested:
          toastQueue.add(
            {
              participant,
              type: notification.type,
            },
            { timeout: NotificationDuration.RECORDING_REQUESTED }
          )
          break
        case NotificationType.PermissionsRemoved: {
          const removedSources = notification?.data?.removedSources
          if (!removedSources?.length) break
          toastQueue.add(
            {
              participant,
              type: notification.type,
              removedSources: removedSources,
            },
            { timeout: NotificationDuration.ALERT }
          )
          break
        }
        default:
          return
      }
    }
    return subscribeToNotifications(room, handleNotification, getSenderRules)
  }, [room, handleEmoji, getSenderRules, isInMyBreakoutRoom, isSplit])

  const triggerNotificationSoundIfRoomIsSmall = useCallback(
    (type: NotificationType) => {
      if (!data) return
      // In a split, the bound counts this browser's room alone, as the toast does.
      const count = isSplit
        ? [...room.remoteParticipants.values()].filter((p) =>
            isInMyBreakoutRoom(p.identity)
          ).length + 1
        : room.numParticipants
      if (count >= data.max_participants_for_sound) return
      triggerNotificationSound(type)
    },
    [room, data, triggerNotificationSound, isSplit, isInMyBreakoutRoom]
  )

  useEffect(() => {
    const showJoinNotification = (participant: Participant) => {
      if (isMobileBrowser() || !isInMyBreakoutRoom(participant.identity)) {
        return
      }
      triggerNotificationSoundIfRoomIsSmall(NotificationType.ParticipantJoined)
      toastQueue.add(
        {
          participant,
          type: NotificationType.ParticipantJoined,
        },
        {
          timeout: NotificationDuration.PARTICIPANT_JOINED,
        }
      )
    }
    room.on(RoomEvent.ParticipantConnected, showJoinNotification)
    return () => {
      room.off(RoomEvent.ParticipantConnected, showJoinNotification)
    }
  }, [room, triggerNotificationSoundIfRoomIsSmall, isInMyBreakoutRoom])

  useEffect(() => {
    const handleAttributeChanged = (
      changedAttributes: Record<string, string>,
      participant: Participant
    ) => {
      if (!participant.isLocal) return
      if ('room_role' in changedAttributes) {
        toastQueue.add(
          {
            participant,
            type: NotificationType.RoleChanged,
            newRole: changedAttributes['room_role'],
          },
          {
            timeout: NotificationDuration.ROLE_CHANGED,
          }
        )
        return
      }
      if (!(SPEAKER_ATTRIBUTE in changedAttributes)) return
      const isSpeaker = changedAttributes[SPEAKER_ATTRIBUTE] === 'true'
      if (!isSpeaker && !hasLockedSource) return
      toastQueue.add(
        {
          participant,
          type: NotificationType.SpeakerChanged,
          isSpeaker,
        },
        {
          timeout: NotificationDuration.ROLE_CHANGED,
        }
      )
    }
    room.on(RoomEvent.ParticipantAttributesChanged, handleAttributeChanged)

    return () => {
      room.off(RoomEvent.ParticipantAttributesChanged, handleAttributeChanged)
    }
  }, [room, hasLockedSource])

  useEffect(() => {
    const removeParticipantNotifications = (participant: Participant) => {
      toastQueue.visibleToasts.forEach((toast) => {
        if (toast.content.participant === participant) {
          toastQueue.close(toast.key)
        }
      })
    }
    room.on(RoomEvent.ParticipantDisconnected, removeParticipantNotifications)
    return () => {
      room.off(
        RoomEvent.ParticipantDisconnected,
        removeParticipantNotifications
      )
    }
  }, [room])

  useEffect(() => {
    const handleNotificationReceived = (
      changedAttributes: Record<string, string>,
      participant: Participant
    ) => {
      if (!participant) return
      if (isMobileBrowser()) return
      if (participant.isLocal) return

      if (!('handRaisedAt' in changedAttributes)) return

      const existingToast = toastQueue.visibleToasts.find(
        (toast) =>
          toast.content.participant === participant &&
          toast.content.type === NotificationType.HandRaised
      )

      if (existingToast && !changedAttributes?.handRaisedAt) {
        toastQueue.close(existingToast.key)
        return
      }

      if (!isInMyBreakoutRoom(participant.identity)) return

      if (!existingToast && !!changedAttributes?.handRaisedAt) {
        triggerNotificationSound(NotificationType.HandRaised)
        toastQueue.add(
          {
            participant,
            type: NotificationType.HandRaised,
          },
          { timeout: NotificationDuration.HAND_RAISED }
        )
      }
    }

    room.on(RoomEvent.ParticipantAttributesChanged, handleNotificationReceived)

    return () => {
      room.off(
        RoomEvent.ParticipantAttributesChanged,
        handleNotificationReceived
      )
    }
  }, [room, triggerNotificationSound, isInMyBreakoutRoom])

  useEffect(() => {
    const closeAllToasts = () => {
      toastQueue.visibleToasts.forEach(({ key }) => toastQueue.close(key))
    }
    room.on(RoomEvent.Disconnected, closeAllToasts)
    return () => {
      room.off(RoomEvent.Disconnected, closeAllToasts)
    }
  }, [room])

  // Without this line, when the component first renders,
  // the 'notifications' namespace might not be loaded yet
  useTranslation(['notifications'])

  return <NotificationProvider />
}
