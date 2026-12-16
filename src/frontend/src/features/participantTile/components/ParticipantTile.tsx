import React from 'react'
import {
  AudioTrack,
  ParticipantTileProps,
  useEnsureTrackRef,
  useFeatureContext,
  useMaybeTrackRefContext,
  useParticipantTile,
  VideoTrack,
  TrackRefContext,
  ParticipantContextIfNeeded,
  useParticipantInfo,
} from '@livekit/components-react'
import {
  isEqualTrackRef,
  isTrackReference,
  TrackReferenceOrPlaceholder,
} from '@livekit/components-core'
import { Track } from 'livekit-client'
import { ParticipantPlaceholder } from './ParticipantPlaceholder'
import { ParticipantTileFocus } from './participantTileFocus/ParticipantTileFocus'
import { FullScreenShareWarning } from './FullScreenShareWarning'
import { ScreenShareZoomableVideo } from '@/features/rooms/livekit/components/ScreenShareZoomableVideo'
import {
  ScreenShareAnnotateButton,
  ScreenShareAnnotationOverlay,
} from '@/features/annotations'
import { annotationsStore } from '@/stores/annotations'
import { useSnapshot } from 'valtio'
import { css } from '@/styled-system/css'
import { useTranslation } from 'react-i18next'
import { getShortcutDescriptorById } from '@/features/shortcuts/catalog'
import { formatShortcutLabel } from '@/features/shortcuts/formatLabels'
import { KeyboardShortcutHint } from './KeyboardShortcutHint'
import { layoutStore, clearPinnedTrack } from '@/stores/layout'
import { ParticipantMetadata } from './ParticipantMetadata'
import { getParticipantColor } from '@/features/rooms/utils/getParticipantColor'

export function TrackRefContextIfNeeded(
  props: React.PropsWithChildren<{
    trackRef?: TrackReferenceOrPlaceholder
  }>
) {
  const hasContext = !!useMaybeTrackRefContext()
  return props.trackRef && !hasContext ? (
    <TrackRefContext.Provider value={props.trackRef}>
      {props.children}
    </TrackRefContext.Provider>
  ) : (
    <>{props.children}</>
  )
}

interface ParticipantTileExtendedProps extends ParticipantTileProps {
  disableMetadata?: boolean
  disableTileControls?: boolean
}

interface ParticipantTrackMediaProps {
  trackReference: TrackReferenceOrPlaceholder
  isScreenShare: boolean
  isRemoteScreenShare: boolean
  screenShareTrackSid?: string
  isAnnotatingThisTile: boolean
  canAnnotate: boolean
  disableTileControls?: boolean
  onSubscriptionStatusChanged: (subscribed: boolean) => void
  autoManageSubscription?: boolean
  tileRef: React.RefObject<HTMLDivElement | null>
}

const ParticipantTrackMedia = ({
  trackReference,
  isScreenShare,
  isRemoteScreenShare,
  screenShareTrackSid,
  isAnnotatingThisTile,
  canAnnotate,
  disableTileControls,
  onSubscriptionStatusChanged,
  autoManageSubscription,
  tileRef,
}: ParticipantTrackMediaProps) => {
  if (!isTrackReference(trackReference)) return null

  if (trackReference.publication.kind !== 'video') {
    return (
      <AudioTrack
        trackRef={trackReference}
        onSubscriptionStatusChanged={onSubscriptionStatusChanged}
      />
    )
  }

  const videoTrack = (
    <VideoTrack
      trackRef={trackReference}
      onSubscriptionStatusChanged={onSubscriptionStatusChanged}
      manageSubscription={autoManageSubscription}
    />
  )

  // Zoom toolbar stays out of picture-in-picture: that window has its own
  // document and the fullscreen API is off. Follow-up PR can restore zoom
  // there without the dead fullscreen button.
  if (isRemoteScreenShare && !disableTileControls) {
    return (
      <ScreenShareZoomableVideo
        tileRef={tileRef}
        trackSid={screenShareTrackSid}
      >
        {videoTrack}
      </ScreenShareZoomableVideo>
    )
  }

  if (!isScreenShare) return videoTrack

  return (
    <div
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
      }}
    >
      {videoTrack}
      <ScreenShareAnnotationOverlay
        trackSid={screenShareTrackSid}
        isAnnotating={isAnnotatingThisTile}
      />
      {!disableTileControls && canAnnotate && (
        <div
          className={css({
            position: 'absolute',
            bottom: '12px',
            right: '12px',
            zIndex: 2,
            display: 'flex',
            alignItems: 'center',
            backgroundColor: 'primaryDark.50',
            borderRadius: '2rem',
            padding: '0.5rem',
            opacity: 0.7,
            transition: 'opacity 200ms linear',
            _hover: {
              opacity: 0.95,
            },
          })}
          style={isAnnotatingThisTile ? { opacity: 0.95 } : undefined}
        >
          <ScreenShareAnnotateButton trackSid={screenShareTrackSid} />
        </div>
      )}
    </div>
  )
}

export const ParticipantTile: (
  props: ParticipantTileExtendedProps & React.RefAttributes<HTMLDivElement>
) => React.ReactNode = /* @__PURE__ */ React.forwardRef<
  HTMLDivElement,
  ParticipantTileExtendedProps
>(function ParticipantTile(
  {
    trackRef,
    children,
    onParticipantClick,
    disableSpeakingIndicator,
    disableMetadata,
    disableTileControls,
    ...htmlProps
  }: ParticipantTileExtendedProps,
  ref
) {
  const trackReference = useEnsureTrackRef(trackRef)
  const { elementProps } = useParticipantTile<HTMLDivElement>({
    htmlProps,
    disableSpeakingIndicator,
    onParticipantClick,
    trackRef: trackReference,
  })
  const autoManageSubscription = useFeatureContext()?.autoSubscription

  const handleSubscribe = React.useCallback(
    (subscribed: boolean) => {
      if (
        trackReference.source &&
        !subscribed &&
        layoutStore.pinnedTrackRef &&
        isEqualTrackRef(trackReference, layoutStore.pinnedTrackRef)
      ) {
        clearPinnedTrack()
      }
    },
    [trackReference]
  )

  const isScreenShare = trackReference.source != Track.Source.Camera
  const isRemoteScreenShare =
    isScreenShare && !trackReference.participant.isLocal
  const screenShareTrackSid =
    isScreenShare && isTrackReference(trackReference)
      ? trackReference.publication.trackSid
      : undefined
  const annotationsSnap = useSnapshot(annotationsStore)
  const isAnnotatingThisTile = Boolean(
    screenShareTrackSid &&
    annotationsSnap.activeTrackSid === screenShareTrackSid
  )
  const [hasKeyboardFocus, setHasKeyboardFocus] = React.useState(false)

  const participantColor = getParticipantColor(trackReference.participant)

  const { identity, name } = useParticipantInfo({
    participant: trackReference.participant,
  })
  const participantName = name || identity || 'Unknown'

  // tileRef: fullscreen target, and the node the focus overlay listens on.
  // setRefs merges it with the forwarded ref on the same node.
  const tileRef = React.useRef<HTMLDivElement>(null)
  const setRefs = React.useCallback(
    (node: HTMLDivElement | null) => {
      ;(tileRef as React.MutableRefObject<HTMLDivElement | null>).current = node
      if (typeof ref === 'function') ref(node)
      else if (ref)
        (ref as React.MutableRefObject<HTMLDivElement | null>).current = node
    },
    [ref]
  )

  const { t } = useTranslation('rooms', { keyPrefix: 'participantTileFocus' })

  const interactiveProps = {
    ...elementProps,
    tabIndex: 0,
    'aria-label': t('containerLabel', { name: participantName }),
    onFocus: (event: React.FocusEvent<HTMLDivElement>) => {
      elementProps.onFocus?.(event)
      const target = event.target as HTMLElement | null
      const isFocusVisible = !!target?.matches?.(':focus-visible')
      setHasKeyboardFocus(isFocusVisible)
    },
    onBlur: (event: React.FocusEvent<HTMLDivElement>) => {
      elementProps.onBlur?.(event)
      const nextTarget = event.relatedTarget as Node | null
      if (!event.currentTarget.contains(nextTarget)) {
        setHasKeyboardFocus(false)
      }
    },
  }

  const trackMedia = (
    <ParticipantTrackMedia
      trackReference={trackReference}
      isScreenShare={isScreenShare}
      isRemoteScreenShare={isRemoteScreenShare}
      screenShareTrackSid={screenShareTrackSid}
      isAnnotatingThisTile={isAnnotatingThisTile}
      canAnnotate={annotationsSnap.canAnnotate}
      disableTileControls={disableTileControls}
      onSubscriptionStatusChanged={handleSubscribe}
      autoManageSubscription={autoManageSubscription}
      tileRef={tileRef}
    />
  )

  return (
    <div ref={setRefs} style={{ position: 'relative' }} {...interactiveProps}>
      <TrackRefContextIfNeeded trackRef={trackReference}>
        <ParticipantContextIfNeeded participant={trackReference.participant}>
          {trackReference.participant.isLocal && (
            <FullScreenShareWarning trackReference={trackReference} />
          )}
          {children ?? (
            <>
              {trackMedia}
              <div className="lk-participant-placeholder">
                <ParticipantPlaceholder
                  color={participantColor}
                  displayedNamed={participantName}
                />
              </div>
              {!disableMetadata && (
                <ParticipantMetadata
                  displayedName={participantName}
                  isScreenShare={isScreenShare}
                  participant={trackReference.participant}
                />
              )}
            </>
          )}
          {!disableMetadata &&
            !disableTileControls &&
            !isAnnotatingThisTile && (
              <ParticipantTileFocus
                trackRef={trackReference}
                tileRef={tileRef}
                hasKeyboardFocus={hasKeyboardFocus}
              />
            )}
        </ParticipantContextIfNeeded>
      </TrackRefContextIfNeeded>
      <KeyboardShortcutHint
        hint={t('toolbarHint', {
          shortcut: formatShortcutLabel(
            getShortcutDescriptorById('open-shortcuts')?.shortcut
          ),
        })}
      />
    </div>
  )
})
