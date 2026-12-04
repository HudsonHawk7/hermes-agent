import { useStore } from '@nanostores/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type * as React from 'react'
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { CodeEditor } from '@/components/chat/code-editor'
import { PageLoader } from '@/components/page-loader'
import { Button } from '@/components/ui/button'
import { ProfileGlyph } from '@/components/ui/profile-glyph'
import { getCronJobs, getProfileSoul, type ProfileInfo, updateProfileSoul } from '@/hermes'
import { useI18n } from '@/i18n'
import { displayPath } from '@/lib/display-path'
import { AlertTriangle, Save } from '@/lib/icons'
import { lazyView } from '@/lib/lazy-view'
import { resolveProfileColor } from '@/lib/profile-color'
import { normalize } from '@/lib/text'
import { notify, notifyError } from '@/store/notifications'
import { $profileColors, $profilesFocusProfile, profileLabel, refreshProfiles } from '@/store/profile'
import { usePortalShell } from '@/store/shell-variant'

import { useRefreshHotkey } from '../hooks/use-refresh-hotkey'
import { AgentsFrameFallback } from '../overlays/page-frame-fallback'
import {
  Panel,
  PanelAddButton,
  PanelBody,
  PanelDetail,
  PanelEmpty,
  PanelHeader,
  PanelList,
  PanelListRow,
  type PanelMenuItem,
  PanelMeta,
  PanelPill,
  PanelSectionLabel
} from '../overlays/panel'

import { CreateProfileDialog } from './create-profile-dialog'
import { DeleteProfileDialog } from './delete-profile-dialog'
import { RenameProfileDialog } from './rename-profile-dialog'
import { routineState } from './routines/routine-model'
import { RoutinesTab } from './routines/routines-tab'
import { routineJobsKey } from './routines/use-routines'

interface ProfilesViewProps {
  onClose: () => void
  /** Opens a kanban card an app's routine run mentions. Omitted in tests. */
  onOpenCard?: (taskId: string) => void
  /** Opens a cron run's transcript on the chat surface. Omitted in tests. */
  onOpenSession?: (sessionId: string) => void
}

const AgentDirectory = lazyView(async () => (await import('../agent-settings/directory')).AgentDirectory)

/** The rail warms this chunk too, so Agents paints without a second Suspense wait. */
export const preloadAgentDirectory = AgentDirectory.preload

export function ProfilesView({
  onClose,
  onOpenCard = () => undefined,
  onOpenSession = () => undefined
}: ProfilesViewProps) {
  return usePortalShell() ? (
    <Suspense fallback={<AgentsFrameFallback onClose={onClose} />}>
      <AgentDirectory onClose={onClose} />
    </Suspense>
  ) : (
    <ProfileManager onClose={onClose} onOpenCard={onOpenCard} onOpenSession={onOpenSession} />
  )
}

function ProfileManager({
  onClose,
  onOpenCard = () => undefined,
  onOpenSession = () => undefined
}: ProfilesViewProps) {
  const { t } = useI18n()
  const p = t.profiles
  const queryClient = useQueryClient()
  const [profiles, setProfiles] = useState<null | ProfileInfo[]>(null)
  const [selectedName, setSelectedName] = useState<null | string>(null)
  const [query, setQuery] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [pendingRename, setPendingRename] = useState<null | ProfileInfo>(null)
  const [pendingDelete, setPendingDelete] = useState<null | ProfileInfo>(null)
  const focusProfile = useStore($profilesFocusProfile)

  // "Manage profiles" in the sidebar switcher asks for the bot the sidebar is
  // on, so a click lands on that bot's page instead of the default (AC 11).
  useEffect(() => {
    if (focusProfile === null) {
      return
    }

    $profilesFocusProfile.set(null)
    setSelectedName(focusProfile)
  }, [focusProfile])

  const refresh = useCallback(async () => {
    try {
      const list = await refreshProfiles()
      setProfiles(list)
      setSelectedName(current => {
        if (current && list.some(p => p.name === current)) {
          return current
        }

        return list.find(p => p.is_default)?.name ?? list[0]?.name ?? null
      })
      // The refresh hotkey reloads the bot's routines with its profile list.
      await queryClient.invalidateQueries({ queryKey: ['routine-jobs'] })
    } catch (err) {
      notifyError(err, p.failedLoad)
    }
  }, [p, queryClient])

  useRefreshHotkey(refresh)

  useEffect(() => {
    void refresh()
  }, [refresh])

  const selected = useMemo(() => {
    if (!profiles) {
      return null
    }

    return profiles.find(p => p.name === selectedName) ?? profiles[0] ?? null
  }, [profiles, selectedName])

  const visibleProfiles = useMemo(() => {
    const q = normalize(query)

    if (!profiles || !q) {
      return profiles ?? []
    }

    return profiles.filter(
      profile => profile.name.toLowerCase().includes(q) || (profile.model ?? '').toLowerCase().includes(q)
    )
  }, [profiles, query])

  // The shared Create/Rename dialogs own the createProfile / renameProfile /
  // updateProfileSoul calls; the panel just selects the resulting profile and
  // re-pulls the list.
  const selectAndRefresh = useCallback(
    async (name: string) => {
      setSelectedName(name)
      await refresh()
    },
    [refresh]
  )

  return (
    <Panel closeLabel={p.close} hideClose onClose={onClose}>
      {!profiles ? (
        <PageLoader label={p.loading} />
      ) : profiles.length === 0 ? (
        <PanelEmpty
          action={
            <Button onClick={() => setCreateOpen(true)} size="sm">
              {p.newProfile}
            </Button>
          }
          description={p.createDesc}
          icon="organization"
          title={p.noProfiles}
        />
      ) : (
        <>
          <PanelHeader subtitle={p.count(profiles.length)} title={p.title} />
          <PanelBody>
            <PanelList
              onSearchChange={setQuery}
              searchLabel={p.search}
              searchPlaceholder={p.search}
              searchValue={query}
            >
              {visibleProfiles.map(profile => (
                <ProfileRow
                  active={selected?.name === profile.name}
                  key={profile.name}
                  menuItems={
                    profile.is_default
                      ? // Renaming the default profile sets a presentation-only
                        // display name (the canonical id stays "default").
                        [{ icon: 'edit', label: p.renameMenu, onSelect: () => setPendingRename(profile) }]
                      : [
                          { icon: 'edit', label: p.renameMenu, onSelect: () => setPendingRename(profile) },
                          {
                            icon: 'trash',
                            label: t.common.delete,
                            onSelect: () => setPendingDelete(profile),
                            tone: 'danger'
                          }
                        ]
                  }
                  onSelect={() => setSelectedName(profile.name)}
                  profile={profile}
                />
              ))}
              <PanelAddButton label={p.newProfile} onClick={() => setCreateOpen(true)} />
            </PanelList>

            {selected ? (
              <ProfileDetail
                key={selected.name}
                onOpenCard={onOpenCard}
                onOpenSession={onOpenSession}
                profile={selected}
              />
            ) : (
              <PanelEmpty description={p.selectPrompt} icon="account" />
            )}
          </PanelBody>
        </>
      )}

      <RenameProfileDialog
        currentName={pendingRename?.name ?? ''}
        isDefault={pendingRename?.is_default ?? false}
        onClose={() => setPendingRename(null)}
        onRenamed={selectAndRefresh}
        open={pendingRename !== null}
      />

      <CreateProfileDialog
        onClose={() => setCreateOpen(false)}
        onCreated={selectAndRefresh}
        open={createOpen}
        profiles={profiles ?? []}
      />

      <DeleteProfileDialog
        onClose={() => setPendingDelete(null)}
        onDeleted={async () => {
          setSelectedName(null)
          await refresh()
        }}
        open={pendingDelete !== null}
        profile={pendingDelete}
      />
    </Panel>
  )
}

function ProfileRow({
  active,
  menuItems,
  onSelect,
  profile
}: {
  active: boolean
  menuItems: PanelMenuItem[]
  onSelect: () => void
  profile: ProfileInfo
}) {
  const { t } = useI18n()
  const colors = useStore($profileColors)

  const routines = useQuery({
    queryKey: routineJobsKey(profile.name),
    queryFn: () => getCronJobs(profile.name),
    staleTime: 0
  })

  const jobs = routines.data ?? []
  const pausedCount = jobs.filter(job => routineState(job) === 'paused').length

  return (
    <PanelListRow
      active={active}
      lead={
        <ProfileGlyph
          aria-hidden="true"
          color={resolveProfileColor(profile.name, colors)}
          isDefault={profile.is_default}
          name={profile.name}
        />
      }
      menuItems={menuItems}
      menuLabel={profileLabel(profile)}
      meta={
        jobs.length > 0 ? (
          <span className="inline-flex items-center gap-1">
            <span>{t.profiles.routineCount(jobs.length)}</span>
            {pausedCount > 0 ? (
              <span className="text-amber-600 dark:text-amber-300">
                · {t.profiles.pausedRoutineCount(pausedCount)}
              </span>
            ) : null}
          </span>
        ) : undefined
      }
      onSelect={onSelect}
      rowKey={profile.name}
      title={profileLabel(profile)}
    />
  )
}

function ProfileDetail({
  onOpenCard,
  onOpenSession,
  profile
}: {
  onOpenCard: (taskId: string) => void
  onOpenSession: (sessionId: string) => void
  profile: ProfileInfo
}) {
  const { t } = useI18n()
  const p = t.profiles
  // Routines is the default tab: the bot page answers "what does this bot do on
  // its own?" before it answers "who is this bot?" (AC 2).
  const [tab, setTab] = useState<'routines' | 'soul'>('routines')

  return (
    <PanelDetail>
      <header className="space-y-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[0.95rem] font-semibold tracking-tight text-foreground">{profileLabel(profile)}</h3>
            {profile.is_default && <PanelPill tone="good">{p.defaultBadge}</PanelPill>}
            {profile.has_env && <PanelPill tone="muted">.env</PanelPill>}
          </div>
          <p
            className="mt-1 truncate font-mono text-[0.66rem] text-muted-foreground/55"
            title={displayPath(profile.path)}
          >
            {displayPath(profile.path)}
          </p>
        </div>

        <PanelMeta
          rows={[
            {
              label: p.modelLabel,
              value: profile.model ? (
                <span className="font-mono">
                  {profile.model}
                  {profile.provider ? <span className="text-muted-foreground/55"> · {profile.provider}</span> : null}
                </span>
              ) : (
                <span className="text-muted-foreground/55">{p.notSet}</span>
              )
            },
            { label: p.skillsLabel, value: profile.skill_count }
          ]}
        />
      </header>

      <div
        aria-label={p.title}
        className="flex items-center gap-1 border-b border-(--ui-border) pb-1"
        role="tablist"
      >
        {(
          [
            { id: 'routines', label: p.routinesTab },
            { id: 'soul', label: p.soulTab }
          ] as const
        ).map(entry => (
          <button
            aria-selected={tab === entry.id}
            className={
              tab === entry.id
                ? 'rounded px-2 py-1 text-[0.74rem] font-medium text-foreground bg-(--ui-row-active-background)'
                : 'rounded px-2 py-1 text-[0.74rem] text-muted-foreground hover:bg-(--ui-row-active-background)/60'
            }
            key={entry.id}
            onClick={() => setTab(entry.id)}
            role="tab"
            type="button"
          >
            {entry.label}
          </button>
        ))}
      </div>

      {tab === 'routines' ? (
        <RoutinesTab
          copy={p}
          cronCopy={t.cron}
          onOpenCard={onOpenCard}
          onOpenSession={onOpenSession}
          profile={profile.name}
        />
      ) : (
        <SoulEditor profileName={profile.name} />
      )}
    </PanelDetail>
  )
}

function SoulEditor({ profileName }: { profileName: string }) {
  const { t } = useI18n()
  const p = t.profiles
  const [content, setContent] = useState('')
  const [original, setOriginal] = useState('')
  const [missing, setMissing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<null | string>(null)
  const requestRef = useRef<string>(profileName)

  // eslint-disable-next-line hermes-desktop/no-atom-mirrored-ref -- legitimate non-atom ref write (see eslint rule comment)
  useEffect(() => {
    requestRef.current = profileName
    setLoading(true)
    setError(null)
    setContent('')
    setOriginal('')
    setMissing(false)

    void (async () => {
      try {
        const soul = await getProfileSoul(profileName)

        if (requestRef.current === profileName) {
          setContent(soul.content)
          setOriginal(soul.content)
          setMissing(soul.exists === false)
        }
      } catch (err) {
        if (requestRef.current === profileName) {
          setError(err instanceof Error ? err.message : p.failedLoadSoul)
        }
      } finally {
        if (requestRef.current === profileName) {
          setLoading(false)
        }
      }
    })()
  }, [p, profileName])

  const dirty = content !== original

  async function handleSave() {
    setSaving(true)
    setError(null)

    try {
      await updateProfileSoul(profileName, content)
      setOriginal(content)
      setMissing(false)
      notify({ kind: 'success', title: p.soulSaved, message: profileName })
    } catch (err) {
      setError(err instanceof Error ? err.message : p.failedSaveSoul)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <PanelSectionLabel className="text-[0.7rem] tracking-[0.14em]">SOUL.md</PanelSectionLabel>
          <p className="text-xs text-muted-foreground">{missing ? p.soulMissing : p.soulDesc}</p>
        </div>
        {dirty && <span className="text-[0.65rem] text-muted-foreground">{p.unsavedChanges}</span>}
      </div>

      {loading ? (
        <PageLoader className="min-h-44" label={p.loadingSoul} />
      ) : (
        <div className="min-h-48">
          <CodeEditor
            filePath="SOUL.md"
            framed
            initialValue={content}
            key={profileName}
            onChange={setContent}
            onSave={() => void handleSave()}
          />
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 rounded bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="flex justify-end">
        <Button disabled={!dirty || saving || loading} onClick={() => void handleSave()} size="sm">
          <Save />
          {saving ? p.saving : p.saveSoul}
        </Button>
      </div>
    </section>
  )
}
