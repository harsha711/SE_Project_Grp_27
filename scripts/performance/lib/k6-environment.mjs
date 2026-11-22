// Keep runner credentials and ambient k6 debugging/output settings out of child tools.
export function k6Environment(env) {
  const keys = ['PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'SYSTEMROOT'];
  return { ...Object.fromEntries(keys.filter(key => env[key] !== undefined).map(key => [key, env[key]])),
    K6_NO_USAGE_REPORT: 'true', NO_PROXY: '*' };
}
