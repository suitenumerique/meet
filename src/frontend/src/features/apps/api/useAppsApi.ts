import { fetchApi } from '@/api/fetchApi'
import { reportError } from '@/features/analytics/telemetry'
import { useRoomData } from '@/features/rooms/livekit/hooks/useRoomData'
import { getLiveKitAuthHeaders } from '@/features/rooms/utils/getLiveKitAuthHeaders'

export const useAppsApi = () => {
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

  const openApp = async (appId: string) => {
    try {
      await request(appId, 'open')
    } catch (e) {
      reportError('generic_failure', e, { context: 'open_app' })
    }
  }

  const closeApp = async (appId: string) => {
    try {
      await request(appId, 'close')
    } catch (e) {
      reportError('generic_failure', e, { context: 'close_app' })
    }
  }

  return {
    fetchLink: (appId: string) => request<{ url: string }>(appId, 'link'),
    openApp,
    closeApp,
  }
}
