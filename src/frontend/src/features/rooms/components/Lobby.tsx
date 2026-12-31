import {
  type ReactNode,
  type RefObject,
  useEffect,
  useRef,
  useState,
} from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation } from '@tanstack/react-query'
import { useSnapshot } from 'valtio'
import { css } from '@/styled-system/css'
import { VStack } from '@/styled-system/jsx'
import { H } from '@/primitives/H'
import { Field } from '@/primitives/Field'
import { Button, Form, Icon, Text } from '@/primitives'
import { LoginButton } from '@/components/LoginButton'
import { Spinner } from '@/primitives/Spinner'
import { keys } from '@/api/queryKeys'
import { queryClient } from '@/api/queryClient'
import type { ApiError } from '@/api/ApiError'
import { useLoginHint } from '@/hooks/useLoginHint'
import { useUser } from '@/features/auth/api/useUser'
import { useConfig } from '@/api/useConfig'
import { saveUsername, userStore } from '@/stores/user'
import { layoutStore } from '@/stores/layout'
import { joinRoom, type JoinRoomParams } from '../api/joinRoom'
import { ApiAccessLevel, type ApiRoom } from '../api/ApiRoom'
import { ApiLobbyStatus } from '../api/requestEntry'
import { useLobby } from '../hooks/useLobby'

const USERNAME_MAX_LENGTH = 50
const USERNAME_INPUT_ID = 'input-name'
const USERNAME_COUNTER_ID = 'input-name-counter'

const LobbyMessage = ({
  title,
  body,
  children,
}: {
  title: string
  body: string
  children?: ReactNode
}) => (
  <VStack alignItems="center" textAlign="center">
    <H lvl={1} margin={false} centered>
      {title}
    </H>
    <Text
      as="p"
      variant="note"
      className={children ? css({ marginBottom: '1.5rem' }) : undefined}
    >
      {body}
    </Text>
    {children}
  </VStack>
)

// Frame around what a visitor is asked for: signing in, or giving a name.
const guestCard = css({
  width: 'full',
  padding: '1.25rem',
  // a bordered card, as the sections of a side panel
  border: '1px solid',
  borderColor: 'gray.100',
  borderRadius: '4px',
})

/**
 * First step for a visitor: joining as a guest is the main action, signing in
 * is offered under it.
 */
const GuestChoice = ({
  onContinue,
  continueRef,
}: {
  onContinue: () => void
  continueRef: RefObject<HTMLButtonElement>
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'join' })
  return (
    <VStack gap="1.5rem" alignItems="center" width="full">
      <H lvl={1} margin={false} centered>
        {t('heading')}
      </H>
      <Button
        ref={continueRef}
        variant="primary"
        onPress={onContinue}
        data-attr="join-as-guest"
      >
        {t('guest.continue')}
        <Icon name="chevron-right" size={20} />
      </Button>
      <VStack gap="1rem" alignItems="center" className={guestCard}>
        <Text as="h2" variant="body" bold margin={false} centered>
          {t('guest.signIn.title')}
        </Text>
        {/* continuing as a guest is the one main action of the screen */}
        <LoginButton proConnectHint={false} variant="secondary" />
        <Text as="p" variant="xsNote" margin={false} centered wrap="balance">
          {t('guest.signIn.note')}
        </Text>
      </VStack>
    </VStack>
  )
}

export const Lobby = ({
  roomId,
  enterRoom,
}: {
  roomId: string
  enterRoom: () => void
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'join' })
  const { data: configData } = useConfig()
  const { isLoggedIn, user } = useUser()
  const { username } = useSnapshot(userStore)
  const { openLoginHint } = useLoginHint()

  const displayName = username || user?.full_name

  // A visitor first chooses between joining as a guest and signing in. One
  // who already gave a name on this device goes straight to the name.
  const [guestStep, setGuestStep] = useState<'choice' | 'name'>(
    username ? 'name' : 'choice'
  )
  // Switching steps unmounts the focused button: the step that replaces it
  // takes the focus, on the name field or on the button to continue as a
  // guest. Not on the first render, where the page keeps its focus order.
  const hasSwitchedStep = useRef(false)
  const continueRef = useRef<HTMLButtonElement>(null)
  const goToGuestStep = (step: 'choice' | 'name') => {
    hasSwitchedStep.current = true
    setGuestStep(step)
  }
  useEffect(() => {
    if (!hasSwitchedStep.current) return
    if (guestStep === 'name') {
      document.getElementById(USERNAME_INPUT_ID)?.focus()
    } else {
      continueRef.current?.focus()
    }
  }, [guestStep])
  // Opt-in: without it, a visitor is asked for a name right away, as before.
  const isNewPrejoin = !!configData?.prejoin?.sign_in_prompt_enabled
  const isGuest = isLoggedIn === false && isNewPrejoin

  // With the new prejoin, someone signed in only has to join: their name can
  // be changed beforehand, in the settings.
  const isNameAsked = isLoggedIn
    ? !isNewPrejoin && !!configData?.authenticated_users_can_edit_display_name
    : true
  const [nameLength, setNameLength] = useState((displayName ?? '').length)

  // Join strategy:
  // 1. Submitting the form asks to join the room, which checks access
  // 2. The response is written to the [keys.room] cache entry, which
  //    Conference reuses without refetching. It holds the LiveKit credentials
  //    when the user may bypass the lobby
  // 3. Otherwise the user waits in the lobby, and the credentials returned
  //    once accepted are added to it
  const {
    mutate: join,
    data: roomData,
    error,
    isError,
  } = useMutation<ApiRoom, ApiError, JoinRoomParams>({
    mutationFn: joinRoom,
    onSuccess: (room) => {
      queryClient.setQueryData([keys.room, roomId], room)
    },
    onError: ({ statusCode }) => {
      // The room component will handle the room creation if the user is authenticated
      if (statusCode == 404) enterRoom()
    },
  })

  const { status, startWaiting } = useLobby({
    roomId,
    username: displayName || 'anonymous',
    onAccepted: (response) => {
      queryClient.setQueryData([keys.room, roomId], {
        ...roomData,
        livekit: response.livekit,
      })
      enterRoom()
    },
  })

  const isRoomDeleted = isError && error?.statusCode == 410
  const lobbyStatus = isRoomDeleted ? ApiLobbyStatus.DELETED : status
  const hasJoinFailed = isError && !isRoomDeleted && error?.statusCode != 404

  const isChoosing =
    isGuest &&
    guestStep === 'choice' &&
    ![
      ApiLobbyStatus.DELETED,
      ApiLobbyStatus.TIMEOUT,
      ApiLobbyStatus.DENIED,
      ApiLobbyStatus.WAITING,
    ].includes(lobbyStatus)

  // The choice offers to sign in: the header does not repeat it.
  useEffect(() => {
    layoutStore.isSignInPromptShown = isChoosing
    return () => {
      layoutStore.isSignInPromptShown = false
    }
  }, [isChoosing])

  const handleSubmit = () => {
    join(
      { roomId, username: displayName || undefined },
      {
        onSuccess: (data) => {
          if (data.livekit) {
            enterRoom()
            return
          }
          if (data.access_level == ApiAccessLevel.TRUSTED) {
            openLoginHint()
          }
          startWaiting()
        },
      }
    )
  }

  switch (lobbyStatus) {
    case ApiLobbyStatus.DELETED:
      return (
        <LobbyMessage title={t('deleted.title')} body={t('deleted.body')} />
      )

    case ApiLobbyStatus.TIMEOUT:
      return (
        <LobbyMessage
          title={t('timeoutInvite.title')}
          body={t('timeoutInvite.body')}
        />
      )

    case ApiLobbyStatus.DENIED:
      return <LobbyMessage title={t('denied.title')} body={t('denied.body')} />

    case ApiLobbyStatus.WAITING:
      return (
        <LobbyMessage title={t('waiting.title')} body={t('waiting.body')}>
          <Spinner />
        </LobbyMessage>
      )

    default:
      if (isChoosing) {
        return (
          <GuestChoice
            onContinue={() => goToGuestStep('name')}
            continueRef={continueRef}
          />
        )
      }
      return (
        <Form
          onSubmit={handleSubmit}
          submitLabel={
            isLoggedIn && isNewPrejoin ? t('joinMeeting') : t('joinLabel')
          }
          submitButtonProps={{
            fullWidth: true,
          }}
          className={isGuest ? guestCard : undefined}
        >
          <VStack marginBottom="base">
            {isGuest ? (
              <div
                className={css({
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  width: 'full',
                })}
              >
                {/* back to the previous step, as in a side panel submenu */}
                <Button
                  variant="tertiaryNeutral"
                  size="sm"
                  square
                  aria-label={t('guest.name.back')}
                  tooltip={t('guest.name.back')}
                  onPress={() => goToGuestStep('choice')}
                >
                  <Icon name="chevron-left" />
                </Button>
                {/* the title of a card, not of the page: one step smaller */}
                <H lvl={1} variant="h2" margin={false}>
                  {t('guest.name.title')}
                </H>
              </div>
            ) : (
              <H lvl={1} margin="sm" centered>
                {t('heading')}
              </H>
            )}
            {isNameAsked && (
              <Field
                type="text"
                onChange={(value: string) => {
                  saveUsername(value)
                  setNameLength(value.length)
                }}
                label={t('usernameLabel')}
                aria-label={t('usernameLabel')}
                id={USERNAME_INPUT_ID}
                defaultValue={displayName}
                validate={(value) => !value && t('errors.usernameEmpty')}
                wrapperProps={{
                  noMargin: true,
                  fullWidth: true,
                }}
                autoComplete="name"
                maxLength={USERNAME_MAX_LENGTH}
                // the counter tells the limit, read with the field
                aria-describedby={isGuest ? USERNAME_COUNTER_ID : undefined}
              />
            )}
            {isGuest && (
              <Text
                id={USERNAME_COUNTER_ID}
                variant="xsNote"
                margin={false}
                // read as the description of the field, not a second time
                aria-hidden="true"
                className={css({
                  alignSelf: 'flex-end',
                  fontVariantNumeric: 'tabular-nums',
                })}
              >
                {nameLength}/{USERNAME_MAX_LENGTH}
              </Text>
            )}
            {hasJoinFailed && (
              <Text variant="warning" role="alert" margin={false} centered>
                {t('errors.joinFailed')}
              </Text>
            )}
          </VStack>
        </Form>
      )
  }
}
