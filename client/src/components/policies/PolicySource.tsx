export function PolicySource({ source }: { source: string }) {
  if (source.startsWith('https://')) {
    return (
      <a className="break-all font-bold text-brand-800 underline underline-offset-2"
        href={source} target="_blank" rel="noreferrer">
        View source
      </a>
    )
  }
  return <>{source}</>
}
