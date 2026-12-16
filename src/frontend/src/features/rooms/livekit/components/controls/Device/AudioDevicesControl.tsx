import { useTranslation } from 'react-i18next'
import {
  useLocalParticipant,
  useTrackToggle,
  UseTrackToggleProps,
} from '@livekit/components-react'
import { Button, Popover, ToggleButton } from '@/primitives'
import { RiArrowUpSLine, RiKeyboardBoxLine } from '@remixicon/react'
import { LocalAudioTrack, Track } from 'livekit-client'

import { ToggleDevice } from './ToggleDevice'
import { css } from '@/styled-system/css'
import { useCanPublishTrack } from '../../../hooks/useCanPublishTrack'
import { useCannotUseDevice } from '../../../hooks/useCannotUseDevice'
import * as React from 'react'
import { SelectDevice } from './SelectDevice'
import { SettingsButton } from './SettingsButton'
import { SettingsDialogExtendedKey } from '@/features/settings/type'
import { TrackSource } from '@livekit/protocol'
import type { ButtonRecipeProps } from '@/primitives/buttonRecipe'
import Source = Track.Source
import { isSafari } from '@/utils/livekit'
import {
  saveAudioInputDeviceId,
  saveAudioInputEnabled,
  saveAudioOutputDeviceId,
  userChoicesStore,
} from '@/stores/userChoices'
import { pushToTalkStore, setPushToTalkEnabled } from '@/stores/pushToTalk'
import { formatPushToTalkKeyLabel } from '@/features/pushToTalk'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'

import { useSnapshot } from 'valtio'

type AudioDevicesControlProps = Omit<
  UseTrackToggleProps<Source.Microphone>,
  'source' | 'onChange'
> & {
  hideMenu?: boolean
}

export const AudioDevicesControl = ({
  hideMenu,
  ...props
}: AudioDevicesControlProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })
  const { t: tRooms } = useTranslation('rooms')
  const announce = useScreenReaderAnnounce()

  const { audioDeviceId, audioOutputDeviceId } = useSnapshot(userChoicesStore)
  const {
    enabled: pushToTalkEnabled,
    keyCode: pushToTalkKeyCode,
    isTalking: isPushToTalkTalking,
  } = useSnapshot(pushToTalkStore)
  const pushToTalkKeyLabel = formatPushToTalkKeyLabel(pushToTalkKeyCode)

  const onChange = React.useCallback(
    (enabled: boolean, isUserInitiated: boolean) =>
      isUserInitiated && !pushToTalkStore.enabled
        ? saveAudioInputEnabled(enabled)
        : null,
    []
  )

  const trackProps = useTrackToggle({
    source: Source.Microphone,
    onChange,
    ...props,
  })

  const { microphoneTrack } = useLocalParticipant()
  const localAudioTrack =
    microphoneTrack?.track instanceof LocalAudioTrack
      ? microphoneTrack.track
      : undefined

  const kind = 'audioinput'
  const cannotUseDevice = useCannotUseDevice(kind)
  const selectLabel = t(`settings.${SettingsDialogExtendedKey.AUDIO}`)

  const canPublishTrack = useCanPublishTrack(TrackSource.MICROPHONE)

  let menuButtonVariant: NonNullable<ButtonRecipeProps>['variant'] =
    'primaryDark'
  if (isPushToTalkTalking && canPublishTrack && !cannotUseDevice) {
    menuButtonVariant = 'primary'
  } else if (!canPublishTrack || !trackProps.enabled || cannotUseDevice) {
    menuButtonVariant = 'error2'
  }

  return (
    <div
      className={css({
        display: 'flex',
        gap: '1px',
      })}
    >
      <ToggleDevice
        {...trackProps}
        isDisabled={!canPublishTrack}
        kind={kind}
        toggle={trackProps.toggle as () => Promise<boolean | undefined>}
        overrideToggleButtonProps={{
          ...(hideMenu
            ? {
                groupPosition: undefined,
              }
            : {}),
        }}
      />
      {!hideMenu && (
        <Popover variant="dark" withArrow={false}>
          <Button
            tooltip={selectLabel}
            aria-label={selectLabel}
            groupPosition="right"
            square
            variant={menuButtonVariant}
          >
            <RiArrowUpSLine />
          </Button>
          {({ close }) => (
            <div
              className={css({
                maxWidth: '36rem',
                padding: '0.15rem',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.5rem',
              })}
            >
              <div
                className={css({
                  display: 'flex',
                  gap: '0.5rem',
                })}
              >
                <div
                  style={{
                    flex: '1 1 0',
                    minWidth: 0,
                  }}
                >
                  <SelectDevice
                    context="room"
                    kind={kind}
                    id={audioDeviceId}
                    track={localAudioTrack}
                    onSubmit={saveAudioInputDeviceId}
                  />
                </div>
                {!isSafari() && (
                  <div
                    style={{
                      flex: '1 1 0',
                      minWidth: 0,
                    }}
                  >
                    <SelectDevice
                      context="room"
                      kind="audiooutput"
                      id={audioOutputDeviceId}
                      onSubmit={saveAudioOutputDeviceId}
                    />
                  </div>
                )}
                <SettingsButton
                  settingTab={SettingsDialogExtendedKey.AUDIO}
                  onPress={close}
                />
              </div>
              <div
                className={css({
                  borderTop: '1px solid rgba(255, 255, 255, 0.12)',
                  paddingTop: '0.45rem',
                })}
              >
                <ToggleButton
                  size="sm"
                  fullWidth
                  variant="primaryDark"
                  isSelected={pushToTalkEnabled}
                  onChange={(next) => {
                    setPushToTalkEnabled(next)
                    announce(
                      tRooms(
                        next
                          ? 'pushToTalk.announced.enabled'
                          : 'pushToTalk.announced.disabled',
                        { key: pushToTalkKeyLabel }
                      ),
                      'polite'
                    )
                    close()
                  }}
                  aria-label={tRooms('pushToTalk.quickToggle.label')}
                  className={css({
                    justifyContent: 'space-between !important',
                    paddingInline: '0.75rem !important',
                  })}
                >
                  <span
                    className={css({
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.45rem',
                    })}
                  >
                    <RiKeyboardBoxLine size={18} />
                    <span>{tRooms('pushToTalk.quickToggle.label')}</span>
                    <kbd
                      className={css({
                        fontFamily: 'monospace',
                        fontSize: '0.75rem',
                        padding: '0.05rem 0.35rem',
                        borderRadius: '4px',
                        border: '1px solid currentColor',
                        opacity: 0.85,
                      })}
                    >
                      {pushToTalkKeyLabel}
                    </kbd>
                  </span>
                  <span
                    className={css({
                      fontSize: '0.75rem',
                      fontWeight: 600,
                      textTransform: 'uppercase',
                    })}
                  >
                    {pushToTalkEnabled
                      ? tRooms('pushToTalk.quickToggle.on')
                      : tRooms('pushToTalk.quickToggle.off')}
                  </span>
                </ToggleButton>
              </div>
            </div>
          )}
        </Popover>
      )}
    </div>
  )
}
