const test = require('node:test');
const assert = require('node:assert/strict');

const { resolvePythonRoot } = require('../scripts/ensure-python-env.js');

test('uses explicit env override when set', () => {
  const result = resolvePythonRoot({
    VYOMIX_PYTHON_ROOT: 'D:\\vyomix-venv',
    LOCALAPPDATA: 'C:\\Users\\recks\\AppData\\Local',
    USERPROFILE: 'C:\\Users\\recks',
    HOME: 'C:\\Users\\recks'
  });

  assert.equal(result, 'D:\\vyomix-venv');
});

test('prefers a non-OneDrive local app-data location by default', () => {
  const result = resolvePythonRoot({
    LOCALAPPDATA: 'C:\\Users\\recks\\AppData\\Local',
    USERPROFILE: 'C:\\Users\\recks',
    HOME: 'C:\\Users\\recks'
  });

  assert.match(result, /Local\\VYOMIX/i);
  assert.doesNotMatch(result, /OneDrive/i);
});
