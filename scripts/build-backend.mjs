import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
const venv = process.platform === 'win32' ? 'backend/.venv/Scripts/python.exe' : 'backend/.venv/bin/python';
const python = process.env.BILLFLOW_PYTHON || (existsSync(venv) ? venv : process.platform === 'win32' ? 'python' : 'python3');
const result = spawnSync(python, ['scripts/build_backend.py'], { stdio: 'inherit' });
if (result.error) console.error(result.error.message);
process.exit(result.status ?? 1);
