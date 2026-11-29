import { useEffect, useState } from 'react'

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useI18n } from '@/i18n'
import { Settings2 } from '@/lib/icons'
import { cn } from '@/lib/utils'
import { notify, notifyError } from '@/store/notifications'

import { CONTROL_TEXT } from './constants'
import { ListRow, SectionHeading, SettingsContent } from './primitives'

/** Not a profile name (`_` is outside the profile id rule), so it cannot collide. */
const LAST_USED = '__last__'

/**
 * Settings ▸ General: "Open Hermes on".
 *
 * Saved on the existing default route (`setDefault` / `clearDefault`), not a
 * second preference file. Last used clears that route so the next bare boot
 * opens the profile you were chatting in.
 */
export function GeneralSettings() {
  const { t } = useI18n()
  const copy = t.settings.startProfile
  const [choices, setChoices] = useState<string[]>([])
  const [value, setValue] = useState(LAST_USED)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    const load = window.hermesDesktop?.profile?.startupChoices

    if (!load) {
      setReady(true)

      return
    }

    let cancelled = false

    void load()
      .then(result => {
        if (cancelled) {
          return
        }

        setChoices(result.choices)
        setValue(result.saved && result.choices.includes(result.saved) ? result.saved : LAST_USED)
        setReady(true)
      })
      .catch(error => {
        if (!cancelled) {
          notifyError(error, copy.unavailable)
          setReady(true)
        }
      })

    return () => {
      cancelled = true
    }
  }, [copy.unavailable])

  const save = async (next: string) => {
    const profile = window.hermesDesktop?.profile

    if (!profile?.setDefault || !profile.clearDefault) {
      notifyError(new Error(copy.unavailable), copy.unavailable)

      return
    }

    setValue(next)

    try {
      if (next === LAST_USED) {
        await profile.clearDefault()
      } else {
        await profile.setDefault({ connectionId: null, profile: next })
      }

      notify({ kind: 'info', message: copy.saved })
    } catch (error) {
      notifyError(error, copy.unavailable)
    }
  }

  return (
    <SettingsContent>
      <SectionHeading icon={Settings2} title={t.settings.nav.general} />
      <p className="mb-2 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
        {copy.description}
      </p>
      <ListRow
        action={
          <Select disabled={!ready} onValueChange={next => void save(next)} value={value}>
            <SelectTrigger aria-label={copy.title} className={cn('min-w-56', CONTROL_TEXT)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={LAST_USED}>{copy.lastUsed}</SelectItem>
              {choices.map(name => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
        title={copy.title}
      />
    </SettingsContent>
  )
}
