const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const rootDir = path.resolve(__dirname, '..');

function resolvePythonRoot(env = process.env) {
  const override = env.VYOMIX_PYTHON_ROOT || env.VYOMIX_PYTHON_HOME;
  if (override) {
    return path.resolve(override);
  }

  const currentUser = env.USERPROFILE || env.HOME || 'C:\\Users\\Default';
  const localAppData = env.LOCALAPPDATA || path.join(currentUser, 'AppData', 'Local');
  const candidates = [
    path.join(localAppData, 'VYOMIX', 'python', '.venv'),
    path.join(localAppData, 'VYOMIX', '.venv'),
    path.join(currentUser, 'VYOMIX', '.venv'),
    path.join(rootDir, '.venv')
  ];

  const preferred = candidates.find(candidate => !candidate.toLowerCase().includes('onedrive')) || candidates[0];
  return preferred;
}

const venvDir = resolvePythonRoot();
const isWindows = process.platform === 'win32';
const pythonExecutable = isWindows
  ? path.join(venvDir, 'Scripts', 'python.exe')
  : path.join(venvDir, 'bin', 'python');
const requirementsFile = path.join(rootDir, 'requirements.txt');
const preferredVersions = isWindows
  ? ['3.12', '3.13', '3.14', '3.11', '3.10', '3']
  : ['3.12', '3.13', '3.14', '3.11', '3.10', '3'];

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: rootDir,
    stdio: 'inherit',
    shell: false,
    ...options,
  });

  if (result.error) {
    console.error(`Failed to run: ${command} ${args.join(' ')}`);
    console.error(result.error.message);
    process.exit(1);
  }

  if (result.status !== 0) {
    process.exit(result.status || 1);
  }
}

function getBootstrapPython() {
  if (isWindows) {
    for (const version of preferredVersions) {
      const result = spawnSync('py', ['-' + version, '-c', 'import sys; print(sys.executable)'], {
        cwd: rootDir,
        stdio: ['ignore', 'pipe', 'pipe'],
        shell: false,
      });

      if (result.status === 0) {
        return { command: 'py', args: ['-' + version] };
      }
    }

    console.warn('No compatible Python 3.10+ runtime was found. Trying to install Python 3.14...');
    const installResult = spawnSync('py', ['install', '3.14'], {
      cwd: rootDir,
      stdio: 'inherit',
      shell: false,
    });

    if (installResult.status === 0) {
      return { command: 'py', args: ['-3.14'] };
    }

    console.error('Unable to find a supported Python 3.10+ runtime. Install Python 3.14 from python.org or run "py install 3.14".');
    process.exit(1);
  }

  for (const command of ['python3.12', 'python3.11', 'python3.10', 'python3']) {
    const result = spawnSync(command, ['-c', 'import sys; print(sys.executable)'], {
      cwd: rootDir,
      stdio: ['ignore', 'pipe', 'pipe'],
      shell: false,
    });

    if (result.status === 0) {
      return { command, args: [] };
    }
  }

  console.error('Unable to find a supported Python 3.10+ runtime. Install Python 3.12 or newer and try again.');
  process.exit(1);
}

if (require.main === module) {
  if (!fs.existsSync(pythonExecutable)) {
    console.log('Creating Python virtual environment for VYOMIX...');
    const bootstrap = getBootstrapPython();
    const bootstrapArgs = isWindows
      ? [...bootstrap.args, '-m', 'venv', venvDir]
      : ['-m', 'venv', venvDir];
    run(bootstrap.command, bootstrapArgs);
  }

  if (!fs.existsSync(pythonExecutable)) {
    console.error(`Python virtual environment is missing at ${pythonExecutable}`);
    process.exit(1);
  }

  if (fs.existsSync(requirementsFile)) {
    console.log('Installing Python dependencies for VYOMIX...');
    run(pythonExecutable, ['-m', 'pip', 'install', '--upgrade', 'pip']);
    run(pythonExecutable, ['-m', 'pip', 'install', '-r', requirementsFile]);
  } else {
    console.warn('No requirements.txt found; skipping dependency installation.');
  }

  const finalCheck = spawnSync(pythonExecutable, ['-c', 'import sys; assert sys.version_info >= (3, 12), "Python 3.12 or newer is required"; import numpy, pandas, sklearn, joblib; print("ok")'], {
    cwd: rootDir,
    stdio: ['ignore', 'pipe', 'pipe'],
    shell: false,
  });

  if (finalCheck.status !== 0) {
    console.error('Python dependency validation failed. Check the import error above and verify the Windows security policy allows native Python extensions.');
    if (finalCheck.stderr) {
      console.error(finalCheck.stderr.toString());
    }
    process.exit(1);
  }

  console.log('Python environment is ready.');
}

module.exports = { resolvePythonRoot };

if (require.main === module) {
  // keep startup behavior for direct execution
}
