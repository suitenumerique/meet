import { fetchApi } from '@/api/fetchApi'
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

  return {
    fetchLink: (appId: string) => request<{ url: string }>(appId, 'link'),
    openApp: (appId: string) => request(appId, 'open'),
    closeApp: (appId: string) => request(appId, 'close'),
  }
}
