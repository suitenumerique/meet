import { useTranslation } from 'react-i18next'
import { fetchApi } from '@/api/fetchApi'
import { reportError } from '@/features/analytics/telemetry'
import { NotificationDuration } from '@/features/notifications/NotificationDuration'
import { NotificationType } from '@/features/notifications/NotificationType'
import { toastQueue } from '@/features/notifications/components/ToastProvider'
import { useRoomData } from '@/features/rooms/livekit/hooks/useRoomData'
import { getLiveKitAuthHeaders } from '@/features/rooms/utils/getLiveKitAuthHeaders'

export const useAppsApi = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const token = useRoomData()?.livekit?.token

  const request = async <T>(
    appId: string,
    action: 'link' | 'open' | 'close'
  ) => {
    if (!token) {
      throw new Error('LiveKit token is not available')
    }
    return fetchApi<T>(`apps/${appId}/${action}/`, {
      method: action === 'link' ? 'GET' : 'POST',
      headers: getLiveKitAuthHeaders(token),
    })
  }

  // Resolve to whether the server did it. The stage follows the app attribute
  // the server sets, so a failed request changes nothing on screen: say it.
  const send = async (appId: string, action: 'open' | 'close') => {
    try {
      await request(appId, action)
      return true
    } catch (e) {
      reportError('generic_failure', e, { context: `${action}_app` })
      toastQueue.add(
        {
          type: NotificationType.AppFailed,
          message: t(action === 'open' ? 'openFailed' : 'closeFailed'),
        },
        { timeout: NotificationDuration.ALERT }
      )
      return false
    }
  }

  return {
    fetchLink: (appId: string) => request<{ url: string }>(appId, 'link'),
    openApp: (appId: string) => send(appId, 'open'),
    closeApp: (appId: string) => send(appId, 'close'),
  }
}
