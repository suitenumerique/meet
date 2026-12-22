import { fetchApiEarly } from './earlyRequests'
import { keys } from './queryKeys'
import { queryClient } from './queryClient'
import { useQuery } from '@tanstack/react-query'
import type { RecordingMode } from '@/features/recording/types'
import type { ApiAccessLevel } from '@/features/rooms/api/ApiRoom'
import type { Track, VideoCodec } from 'livekit-client'
type Source = Track.Source

export interface ApiConfig {
  analytics?: {
    id: string
    host: string
    flags_api_host?: string
  }
  support?: {
    widget_script_url?: string
    widget_api_url?: string
    widget_channel?: string
    help_article_transcript: string
    help_article_recording: string
    help_article_more_tools: string
  }
  feedback: {
    url: string
  }
  documentation_url?: string
  technical_documentation_url?: string
  external_home_url?: string
  silence_livekit_debug_logs?: boolean
  is_silent_login_enabled?: boolean
  custom_css_url?: string
  use_french_gov_footer?: boolean
  use_proconnect_button?: boolean
  allow_unregistered_rooms?: boolean
  idle_disconnect_warning_delay?: number
  recording?: {
    is_enabled?: boolean
    available_modes?: RecordingMode[]
    expiration_days?: number
    max_duration?: number
    encoding?: {
      is_custom_enabled: boolean
      available_resolutions: string[]
      available_profiles: string[]
      default_resolution?: string | null
      default_profile?: string | null
    }
    authenticated_participants_enabled?: boolean
  }
  background_image: {
    upload_is_enabled: boolean
    max_size: number
    max_count_by_user: number
    allowed_extensions: string[]
    allowed_mimetypes: string[]
  }
  subtitle: {
    enabled: boolean
  }
  diagnostics: {
    connection_test_enabled?: boolean
  }
  telephony: {
    enabled: boolean
    international_phone_number?: string
    default_country?: string
  }
  resource?: {
    default_access_level?: ApiAccessLevel
  }
  manifest_link?: string
  livekit: {
    url: string
    force_wss_protocol: boolean
    enable_firefox_proxy_workaround: boolean
    default_sources: Source[]
    default_video_codec: VideoCodec
    reconnect?: {
      backoff_enabled: boolean
      base_delay_ms: number
      max_delay_ms: number
      give_up_after_ms: number
      backoff_reset_ms: number
    }
  }
  transcription_destination?: string
  max_participants_for_sound: number
  auto_mute_on_join_threshold: number
  authenticated_users_can_edit_display_name: boolean
  // The languages of the instance by priority, each with its name in the
  // language of the request, and the default one among them.
  LANGUAGES?: [code: string, name: string][]
  LANGUAGE_CODE?: string
}

const fetchConfig = (): Promise<ApiConfig> => {
  return fetchApiEarly<ApiConfig>(`config/`)
}

export const configQueryOptions = {
  queryKey: [keys.config],
  queryFn: fetchConfig,
  staleTime: Infinity,
}

export const useConfig = () => {
  return useQuery(configQueryOptions)
}

export const getConfig = () => queryClient.ensureQueryData(configQueryOptions)
