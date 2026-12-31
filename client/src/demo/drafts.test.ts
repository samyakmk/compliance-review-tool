import { expect, it } from 'vitest'
import { attachDemoAsset } from './demoAssetFile'

it('turns edited copy into a supported multipart file without leaking draft fields', async () => {
  const form = new FormData()
  form.set('demo_copy', ' Updated creative. ')
  form.set('demo_format', 'txt')
  await attachDemoAsset(form, 'demo-campaign')
  const file = form.get('file')
  expect(file).toBeInstanceOf(File)
  expect(file).toMatchObject({ name: 'demo-campaign.txt', type: 'text/plain' })
  expect(await (file as File).text()).toBe('Updated creative.\n')
  expect(form.has('demo_copy')).toBe(false)
  expect(form.has('demo_format')).toBe(false)
})
