import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it } from 'vitest'
import { App } from './App'

function renderRoute(path: string) {
  return renderToStaticMarkup(<StaticRouter location={path}><App /></StaticRouter>)
}

describe('ClearPath routes', () => {
  it.each([
    ['/submit', 'Submission portal'],
    ['/queue', 'Review queue'],
    ['/reviews/CP-1048', 'Spring personal loan campaign'],
    ['/policies', 'Policy library'],
  ])('opens %s with an active navigation item', (path, title) => {
    const markup = renderRoute(path)
    expect(markup).toMatch(new RegExp(`<h1[^>]*>${title}</h1>`))
    expect(markup).toMatch(new RegExp(`<a (?=[^>]*href="${path}")(?=[^>]*aria-current="page")[^>]*>`))
  })

  it('opens a specific version and finding from the queue', () => {
    const markup = renderRoute('/reviews/CP-1046')
    expect(markup).toContain('Everyday Rewards launch')
    expect(markup).toContain('Rewards exclusions missing')
    expect(markup).not.toContain('Unsupported approval guarantee')
  })

  it('offers a way back to the queue for an unknown review', () => {
    const markup = renderRoute('/reviews/unknown')
    expect(markup).toContain('Review unavailable')
    expect(markup).toContain('href="/queue">Back to review queue')
  })
})
