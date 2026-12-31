import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it } from 'vitest'
import { App } from './App'
import { profileDestination, profileTools } from './profileNavigation'

describe('ClearPath profile picker', () => {
  it('renders a standalone home screen', () => {
    const markup = renderToStaticMarkup(<StaticRouter location="/"><App /></StaticRouter>)
    expect(markup).toMatch(/<h1[^>]*>Choose a demo profile<\/h1>/)
    expect(markup).not.toContain('Main navigation')
    expect(markup).not.toContain('<aside')
  })

  it('includes the review workspace in the reviewer sidebar', () => {
    expect(profileTools('reviewer').map(({ path }) => path)).toEqual(['/queue', '/reviews', '/policies'])
    expect(profileDestination('reviewer')).toBe('/queue')
    expect(profileDestination('reviewer', '/reviews')).toBe('/reviews')
    expect(profileDestination('submitter', '/reviews')).toBe('/submit')
    expect(profileDestination('policy_admin', '/reviews')).toBe('/policies')
    expect(profileDestination('reviewer', '/policies')).toBe('/policies')
    expect(profileDestination('policy_admin', '/policies')).toBe('/policies')
    expect(profileDestination('submitter', '/policies')).toBe('/submit')
  })

  it('keeps valid deep links and sends unavailable routes to the selected role’s tool', () => {
    const submission = '/reviews/7697e31c-d079-41f5-8db6-a16eb49fa3a2'
    expect(profileDestination('submitter', submission)).toBe(submission)
    expect(profileDestination('reviewer', '/queue?status=Approved')).toBe('/queue?status=Approved')
    expect(profileDestination('submitter', '/queue')).toBe('/submit')
    expect(profileDestination('reviewer', '/submit')).toBe('/queue')
    expect(profileDestination('policy_admin', submission)).toBe('/policies')
    expect(profileDestination('reviewer', '//example.test/queue')).toBe('/queue')
  })
})
