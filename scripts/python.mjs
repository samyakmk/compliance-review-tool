import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const server = join(root, 'server')
const venv = join(server, '.venv')
const windows = process.platform === 'win32'
const python = join(venv, windows ? 'Scripts/python.exe' : 'bin/python')
const [command, ...args] = process.argv.slice(2)

function run(program, args, cwd) {
  const result = spawnSync(program, args, { cwd, stdio: 'inherit' })
  if (result.error) {
    console.error(result.error.message)
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1)
  }
}

if (command === 'setup') {
  if (!existsSync(python)) {
    const bootstrapPython = process.env.PYTHON_BIN || (windows ? 'python' : 'python3')
    run(bootstrapPython, [
      '-c',
      'import sys; sys.exit("ClearPath requires Python 3.12 or newer.") if sys.version_info < (3, 12) else None',
    ], server)
    run(bootstrapPython, ['-m', 'venv', venv], server)
  }
  run(process.execPath, [process.env.npm_execpath, 'ci', '--no-audit', '--no-fund'], root)
  run(python, ['-m', 'pip', 'install', '-r', 'requirements-dev.txt'], server)
} else {
  if (!existsSync(python)) {
    console.error('Run npm run setup to create the server virtual environment.')
    process.exit(1)
  }
  run(python, [command, ...args], server)
}
