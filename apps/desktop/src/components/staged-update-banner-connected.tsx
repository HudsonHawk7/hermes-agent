import { useStore } from '@nanostores/react'
import { useCallback } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { requestComposerDraftFlush } from '@/app/chat/composer/composer-draft-registry'
import { primaryRouteSelectedSessionId } from '@/app/routes'
import { $activeGatewayProfile } from '@/store/profile'
import { $selectedStoredSessionId, requestSessionResume } from '@/store/session'

import { StagedUpdateBannerHost, type StagedUpdateStatus } from './staged-update-banner'
import { reopenStagedChat } from './staged-update-resume'

const EMPTY: StagedUpdateStatus = {
  ready: false,
  updated: false,
  sessionId: null,
  profile: null,
  stagedCommit: null
}

/** The banner wired to the desktop bridge, the open profile, and the stored chat. */
export function ConnectedStagedUpdateBanner() {
  const location = useLocation()
  const navigate = useNavigate()
  const profile = useStore($activeGatewayProfile)
  const storedSessionId = useStore($selectedStoredSessionId)
  const sessionId = primaryRouteSelectedSessionId(location.pathname, storedSessionId)
  const resumeSession = useCallback((id: string) => {
    reopenStagedChat(id, requestSessionResume, navigate)
  }, [navigate])
  const readStatus = useCallback(
    () => window.hermesDesktop?.stagedUpdate?.status() ?? Promise.resolve(EMPTY),
    []
  )
  const restart = useCallback(
    (payload: { profile: string | null; sessionId: string | null }) =>
      window.hermesDesktop?.stagedUpdate?.restart(payload) ?? Promise.resolve({ ok: false, error: 'Desktop bridge unavailable' }),
    []
  )
  const ack = useCallback(
    () => window.hermesDesktop?.stagedUpdate?.ack() ?? Promise.resolve({ ok: false }),
    []
  )
  return (
    <StagedUpdateBannerHost
      ack={ack}
      flush={requestComposerDraftFlush}
      profile={profile}
      readStatus={readStatus}
      restart={restart}
      resumeSession={resumeSession}
      sessionId={sessionId}
    />
  )
}
