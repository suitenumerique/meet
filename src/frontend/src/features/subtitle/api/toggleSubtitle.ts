import { useMutation, type UseMutationOptions } from '@tanstack/react-query'
import { fetchApi } from '@/api/fetchApi'
import type { ApiError } from '@/api/ApiError'
import type { ApiRoom } from '@/features/rooms/api/ApiRoom'
import { getLiveKitAuthHeaders } from '@/features/rooms/utils/getLiveKitAuthHeaders'

export interface ToggleSubtitleParams {
  id: string
  token: string
  enabled: boolean
}

const toggleSubtitle = ({
  id,
  token,
  enabled,
}: ToggleSubtitleParams): Promise<ApiRoom> => {
  return fetchApi(`rooms/${id}/toggle-subtitle/`, {
    method: 'POST',
    headers: getLiveKitAuthHeaders(token),
    body: JSON.stringify({ enabled }),
  })
}

export function useToggleSubtitle(
  options?: UseMutationOptions<ApiRoom, ApiError, ToggleSubtitleParams>
) {
  return useMutation<ApiRoom, ApiError, ToggleSubtitleParams>({
    mutationFn: toggleSubtitle,
    ...options,
  })
}
