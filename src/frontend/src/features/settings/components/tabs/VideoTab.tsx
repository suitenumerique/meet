import { DialogProps, Field } from '@/primitives'

import { TabPanel, type TabPanelProps } from '@/primitives/Tabs'
import { useMediaDeviceSelect, useRoomContext } from '@livekit/components-react'
import { useTranslation } from 'react-i18next'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { css } from '@/styled-system/css'
import {
  createLocalVideoTrack,
  type LocalVideoTrack,
  Track,
  VideoPresets,
  VideoQuality,
} from 'livekit-client'
import { BackgroundProcessorFactory } from '@/features/rooms/livekit/components/blur'
import {
  saveVideoInputDeviceId,
  saveVideoPublishResolution,
  saveVideoSubscribeQuality,
  userChoicesStore,
  VIDEO_RESOLUTIONS,
  VideoResolution,
} from '@/stores/userChoices'
import { RowWrapper } from './layout/RowWrapper'
import { useSnapshot } from 'valtio'
import {
  disablePerformanceMode,
  enablePerformanceMode,
  PERFORMANCE_MODES,
  performanceModeStore,
} from '@/stores/performanceMode'
import { useVideoProfile } from '@/features/performance/hooks/useVideoProfile'
import {
  capPublishResolution,
  capSubscribeQuality,
} from '@/features/performance/profiles'
import { captureEvent } from '@/features/analytics/telemetry'

export type VideoTabProps = Pick<DialogProps, 'onOpenChange'> &
  Pick<TabPanelProps, 'id'>

type DeviceItems = Array<{ value: string; label: string }>

const EMPTY_PROPS = {}

export const VideoTab = ({ id }: VideoTabProps) => {
  const { t } = useTranslation('settings', { keyPrefix: 'video' })
  const room = useRoomContext()
  const { localParticipant } = room

  const {
    videoDeviceId,
    processorConfig,
    videoPublishResolution,
    videoSubscribeQuality,
  } = useSnapshot(userChoicesStore)

  // While a performance mode is on, the resolutions show what it lets through
  // and cannot be changed: the saved choices come back with the mode off.
  const performanceModes = useSnapshot(performanceModeStore)
  const videoProfile = useVideoProfile()
  const overriddenProps = videoProfile
    ? { isDisabled: true, description: t('resolution.overridden') }
    : EMPTY_PROPS

  const [videoElement, setVideoElement] = useState<HTMLVideoElement | null>(
    null
  )

  const videoCallbackRef = useCallback((element: HTMLVideoElement | null) => {
    setVideoElement(element)
  }, [])

  const { devices: devicesIn, setActiveMediaDevice: setActiveMediaDeviceIn } =
    useMediaDeviceSelect({ kind: 'videoinput' })

  const itemsIn: DeviceItems = devicesIn.map((d) => ({
    value: d.deviceId,
    label: d.label,
  }))

  // The Permissions API is not fully supported in Firefox and Safari, and attempting to use it for camera permissions
  // may raise an error. As a workaround, we infer camera permission status by checking if the list of camera input
  // devices (devicesIn) is non-empty. If the list has one or more devices, we assume the user has granted camera access.
  const isCamEnabled = devicesIn?.length > 0

  const disabledProps = isCamEnabled
    ? EMPTY_PROPS
    : {
        placeholder: t('permissionsRequired'),
        isDisabled: true,
      }

  const handleVideoResolutionChange = async (key: VideoResolution) => {
    saveVideoPublishResolution(key)
    const videoTrack = localParticipant.getTrackPublication(
      Track.Source.Camera
    )?.track
    if (!videoTrack) {
      return
    }

    await videoTrack.restartTrack({
      resolution: VideoPresets[key].resolution,
      deviceId: { exact: videoDeviceId },
      processor:
        BackgroundProcessorFactory.fromProcessorConfig(processorConfig),
    })
  }

  useEffect(() => {
    let videoTrack: LocalVideoTrack | null = null

    const setUpVideoTrack = async () => {
      if (videoElement) {
        videoTrack = await createLocalVideoTrack({ deviceId: videoDeviceId })
        videoTrack.attach(videoElement)
      }
    }

    setUpVideoTrack()

    return () => {
      if (videoElement && videoTrack) {
        videoTrack.detach()
        videoTrack.stop()
      }
    }
  }, [videoDeviceId, videoElement])

  const resolutionItems = useMemo(() => {
    const labels: Record<VideoResolution, string> = {
      h1080: `${t('resolution.publish.items.veryHigh')} (1080p)`,
      h720: `${t('resolution.publish.items.high')} (720p)`,
      h360: `${t('resolution.publish.items.medium')} (360p)`,
      h180: `${t('resolution.publish.items.low')} (180p)`,
    }
    return VIDEO_RESOLUTIONS.map((value) => ({ value, label: labels[value] }))
  }, [t])

  const videoQualityItems = useMemo(() => {
    return [
      {
        value: VideoQuality.HIGH.toString(),
        label: t('resolution.subscribe.items.high'),
      },
      {
        value: VideoQuality.MEDIUM.toString(),
        label: t('resolution.subscribe.items.medium'),
      },
      {
        value: VideoQuality.LOW.toString(),
        label: t('resolution.subscribe.items.low'),
      },
    ]
  }, [t])

  return (
    <TabPanel padding={'md'} flex id={id}>
      <RowWrapper heading={t('camera.heading')}>
        <Field
          type="select"
          label={t('camera.label')}
          items={itemsIn}
          selectedKey={videoDeviceId}
          onSelectionChange={async (key) => {
            await setActiveMediaDeviceIn(key as string)
            saveVideoInputDeviceId(key as string)
          }}
          {...disabledProps}
          style={{
            width: '100%',
          }}
        />
        <div
          role="status"
          aria-label={t(
            `camera.previewAriaLabel.${localParticipant.isCameraEnabled ? 'enabled' : 'disabled'}`
          )}
        >
          {localParticipant.isCameraEnabled ? (
            <>
              {/* eslint-disable jsx-a11y/media-has-caption */}
              <video
                ref={videoCallbackRef}
                style={{
                  display: !localParticipant.isCameraEnabled
                    ? 'none'
                    : undefined,
                }}
                className={css({
                  transform: 'rotateY(180deg)',
                  height: '69px',
                  width: '160px',
                })}
                disablePictureInPicture
                disableRemotePlayback
              />
            </>
          ) : (
            <span
              className={css({
                display: 'flex',
                justifyContent: 'center',
                textAlign: 'center',
              })}
            >
              {t('camera.disabled')}
            </span>
          )}
        </div>
      </RowWrapper>
      <RowWrapper heading={t('resolution.heading')}>
        <Field
          type="select"
          label={t('resolution.publish.label')}
          items={resolutionItems}
          selectedKey={
            videoPublishResolution &&
            capPublishResolution(videoPublishResolution, videoProfile)
          }
          onSelectionChange={async (key) => {
            await handleVideoResolutionChange(key as VideoResolution)
          }}
          {...overriddenProps}
          style={{
            width: '100%',
          }}
        />
        <></>
      </RowWrapper>
      <RowWrapper>
        <Field
          type="select"
          label={t('resolution.subscribe.label')}
          items={videoQualityItems}
          selectedKey={capSubscribeQuality(
            videoSubscribeQuality,
            videoProfile
          ).toString()}
          onSelectionChange={(key) => {
            if (key == undefined) return
            saveVideoSubscribeQuality(Number(String(key)))
          }}
          {...overriddenProps}
          style={{
            width: '100%',
          }}
        />
        <></>
      </RowWrapper>
      {PERFORMANCE_MODES.map((mode, index) => (
        <RowWrapper
          key={mode}
          heading={index === 0 ? t('performance.heading') : undefined}
        >
          <Field
            type="switch"
            label={t(`performance.${mode}.label`)}
            description={t(`performance.${mode}.description`)}
            isSelected={performanceModes[mode].enabled}
            onChange={(isSelected) => {
              captureEvent('performance-mode-toggled', {
                mode,
                enabled: isSelected,
              })
              if (isSelected) {
                enablePerformanceMode(mode, 'manual')
              } else {
                disablePerformanceMode(mode)
              }
            }}
            wrapperProps={{
              noMargin: index === PERFORMANCE_MODES.length - 1,
              fullWidth: true,
            }}
          />
          <></>
        </RowWrapper>
      ))}
    </TabPanel>
  )
}
