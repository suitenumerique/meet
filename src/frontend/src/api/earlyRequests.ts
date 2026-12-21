import { apiUrl } from './apiUrl'
import { fetchApi, readApiResponse } from './fetchApi'
import { getAccessToken } from '@/stores/accessToken'

declare global {
  interface Window {
    __meetEarlyRequests?: Record<string, Promise<Response>>
  }
}

/**
 * Core API requests (e.g. /config, /me) are initiated directly from
 * index.html to fetch data as early as possible, before the bundle loads.
 */
const takeEarlyRequest = (url: string) => {
  if (typeof window === 'undefined') return undefined
  const requests = window.__meetEarlyRequests
  const request = requests?.[url]
  if (requests && request) delete requests[url]
  return request
}

export const fetchApiEarly = async <T = Record<string, unknown>>(
  url: string
): Promise<T> => {
  // Early requests left with the session cookie only: they cannot stand for
  // a request authenticated by the access token of the embedded mode.
  if (getAccessToken()) return fetchApi<T>(url)

  const request = takeEarlyRequest(apiUrl(url))
  if (!request) return fetchApi<T>(url)

  let response: Response
  try {
    response = await request
  } catch {
    // The early request never reached the api: ask again.
    return fetchApi<T>(url)
  }
  return readApiResponse<T>(response)
}
