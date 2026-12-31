export function DemoAssetFields({ copy, onChange, onUseFile, image = false }: {
  copy: string
  onChange: (copy: string) => void
  onUseFile: () => void
  image?: boolean
}) {
  return (
    <div className="space-y-3 rounded-lg border border-line bg-canvas p-4">
      <label className="field-label">Generated marketing asset
        <textarea className="field resize-y" name="demo_copy" rows={9} maxLength={2500}
          required value={copy} onChange={(event) => onChange(event.target.value)} />
      </label>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className="field-label">Asset format
          <select name="demo_format" className="field" defaultValue={image ? 'png' : 'txt'}>
            <option value="txt">Plain text (.txt)</option>
            <option value="png">Designed creative (.png)</option>
          </select>
        </label>
        <button type="button" className="button button-compact" onClick={onUseFile}>Use a file instead</button>
      </div>
    </div>
  )
}
