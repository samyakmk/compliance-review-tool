import { ApiError } from '../api'

function wrap(text: string, context: CanvasRenderingContext2D, width: number) {
  const lines: string[] = []
  let line = ''
  for (const word of text.trim().split(/\s+/)) {
    const next = line ? line + ' ' + word : word
    if (context.measureText(next).width <= width) {
      line = next
      continue
    }
    if (line) lines.push(line)
    line = ''
    for (const character of word) {
      if (context.measureText(line + character).width > width) {
        lines.push(line)
        line = ''
      }
      line += character
    }
  }
  lines.push(line)
  return lines
}

async function renderCreative(copy: string) {
  const canvas = document.createElement('canvas')
  const context = canvas.getContext('2d')
  if (!context) throw new ApiError(422, 'Could not create a PNG. Choose plain text and try again.')
  const paragraphs = copy.split(/\n+/).filter((line) => line.trim())
  const blocks = paragraphs.map((paragraph, index) => {
    const font = index === 0 ? 'bold 54px sans-serif' : '30px sans-serif'
    context.font = font
    const lines = wrap(paragraph, context, 816)
    return { font, lines, height: index === 0 ? 62 : 42 }
  })
  canvas.width = 960
  canvas.height = 140 + blocks.reduce((height, block) => height + block.height * block.lines.length + 22, 0)
  context.fillStyle = '#eef5ed'
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.fillStyle = '#21433a'
  context.fillRect(0, 0, canvas.width, 14)
  context.textBaseline = 'top'
  let y = 70
  for (const block of blocks) {
    context.font = block.font
    for (const line of block.lines) {
      context.fillText(line, 72, y)
      y += block.height
    }
    y += 22
  }
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new ApiError(422, 'Could not create a PNG. Choose plain text and try again.'))
    }, 'image/png')
  })
}

export async function attachDemoAsset(form: FormData, name: string) {
  const input = form.get('demo_copy')
  if (typeof input !== 'string') return
  const copy = input.trim()
  if (!copy) throw new ApiError(422, 'Enter the marketing copy.')
  const image = form.get('demo_format') === 'png'
  const filename = name + (image ? '.png' : '.txt')
  const file = image
    ? new File([await renderCreative(copy)], filename, { type: 'image/png' })
    : new File([copy + '\n'], filename, { type: 'text/plain' })
  form.set('file', file)
  form.delete('demo_copy')
  form.delete('demo_format')
}
