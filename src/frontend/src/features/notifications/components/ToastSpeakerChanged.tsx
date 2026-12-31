import { useToast } from 'react-aria'
import { useRef } from 'react'

import { type ToastProps } from './Toast'
import { useTranslation } from 'react-i18next'
import { ToastCard } from './ToastCard'

export function ToastSpeakerChanged({ state, ...props }: Readonly<ToastProps>) {
  const { t } = useTranslation('notifications', { keyPrefix: 'speakerChanged' })
  const ref = useRef(null)
  const { toastProps, contentProps } = useToast(props, state, ref)

  return (
    <ToastCard {...toastProps} ref={ref} contentProps={contentProps}>
      {t(props.toast.content.isSpeaker ? 'granted' : 'removed')}
    </ToastCard>
  )
}
