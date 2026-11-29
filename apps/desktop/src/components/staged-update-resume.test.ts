import { describe, expect, it, vi } from 'vitest'

import { sessionRoute } from '@/app/routes'

import { reopenStagedChat } from './staged-update-resume'

describe('reopenStagedChat', () => {
  it('opens the stored chat instead of only setting a resume atom', () => {
    const resume = vi.fn()
    const navigate = vi.fn()
    reopenStagedChat('  chat-9  ', resume, navigate)
    expect(resume).toHaveBeenCalledWith('chat-9')
    expect(navigate).toHaveBeenCalledWith(sessionRoute('chat-9'))
  })

  it('does not navigate when there is no stored chat', () => {
    const resume = vi.fn()
    const navigate = vi.fn()
    reopenStagedChat('   ', resume, navigate)
    expect(resume).not.toHaveBeenCalled()
    expect(navigate).not.toHaveBeenCalled()
  })
})
