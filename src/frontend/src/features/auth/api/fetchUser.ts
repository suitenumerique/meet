import { ApiError } from '@/api/ApiError'
import { fetchApiEarly } from '@/api/earlyRequests'
import { queryClient } from '@/api/queryClient'
import { configQueryOptions } from '@/api/useConfig'
import { type ApiUser } from './ApiUser'
import { attemptSilentLogin, canAttemptSilentLogin } from '../utils/silentLogin'
import { getAccessToken } from '@/stores/accessToken'

const SILENT_LOGIN_PARAM = 'silentLogin'

const isSilentLoginDisabledByUrl = () => {
  if (typeof window === 'undefined') return false
  const value = new URLSearchParams(window.location.search).get(
    SILENT_LOGIN_PARAM
  )
  return value === 'false'
}

/** Await config only on 401, using the cache shared with useConfig. */
const isSilentLoginEnabled = async () => {
  if (isSilentLoginDisabledByUrl()) return false
  try {
    const config = await queryClient.ensureQueryData(configQueryOptions)
    return config.is_silent_login_enabled === true
  } catch {
    return false
  }
}

/** Fetch the current user, returning false on 401 to avoid query retries. */
export const fetchUser = (
  opts: {
    attemptSilent?: boolean
  } = {
    attemptSilent: true,
  }
): Promise<ApiUser | false> => {
  return new Promise((resolve, reject) => {
    fetchApiEarly<ApiUser>('/users/me/')
      .then(resolve)
      .catch(async (error) => {
        if (error instanceof ApiError && error.statusCode === 401) {
          // Skip silent login in embedded (token) mode.
          // Recheck the shared cooldown after awaiting config.
          const isRedirecting =
            opts.attemptSilent &&
            !getAccessToken() &&
            canAttemptSilentLogin() &&
            (await isSilentLoginEnabled()) &&
            attemptSilentLogin(30)

          // Keep the promise pending during an OIDC redirect.
          if (!isRedirecting) {
            resolve(false)
          }
        } else {
          reject(error)
        }
      })
  })
}
