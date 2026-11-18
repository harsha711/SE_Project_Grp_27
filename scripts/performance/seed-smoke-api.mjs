import { readConfig } from '../../tests/k6/lib/config.mjs';

class ProvisionError extends Error {}

async function main() {
  if (process.argv.length !== 3 || process.argv[2] !== '--confirm-staging' ||
      process.env.TARGET_ENV !== 'staging') {
    throw new ProvisionError('Set TARGET_ENV=staging and pass --confirm-staging for the dedicated account');
  }
  const config = readConfig({ ...process.env, COMPONENT: 'backend' });
  if (config.email.length > 254 || !/^\S+@\S+\.\S+$/.test(config.email) || config.password.length < 8) {
    throw new ProvisionError('Provide a valid dedicated TEST_EMAIL and TEST_PASSWORD of at least eight characters');
  }
  // Explicit confirmation is an operator assertion, not proof that a URL reaches staging.
  const request = async (path, body, token) => {
    const response = await fetch(`${config.backendUrl}${path}`, {
      method: body ? 'POST' : 'GET', redirect: 'error', signal: AbortSignal.timeout(10000),
      headers: { ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    return { status: response.status, body: await response.json() };
  };
  const credentials = { email: config.email, password: config.password };
  const identity = result => result.body?.success === true &&
    result.body.data?.user?.email === config.email && result.body.data.user.role === 'user' &&
    typeof result.body.data.user.id === 'string' && result.body.data.user.id.length > 0 &&
    typeof result.body.data.accessToken === 'string' && result.body.data.accessToken.length > 0;

  const health = await request('/api/health/ready');
  if (health.status !== 200 || health.body?.status !== 'ready') {
    throw new ProvisionError('The selected staging backend is not ready; no registration was attempted');
  }
  let login = await request('/api/users/login', credentials);
  let created = false;
  if (login.status === 401) {
    const registration = await request('/api/users/register', { name: 'k6 Smoke User', ...credentials });
    if (registration.status !== 201 || !identity(registration)) {
      throw new ProvisionError('Registration failed or the account already exists with different credentials; no reset was attempted');
    }
    created = true;
    login = await request('/api/users/login', credentials);
  }
  if (login.status !== 200 || !identity(login)) {
    throw new ProvisionError('Could not verify a normal-user smoke account; no account reset was attempted');
  }
  const profile = await request('/api/users/profile', undefined, login.body.data.accessToken);
  if (profile.status !== 200 || profile.body?.success !== true ||
      profile.body.data?.user?.id !== login.body.data.user.id ||
      profile.body.data.user.email !== config.email || profile.body.data.user.role !== 'user' ||
      profile.body.data.user.isActive !== true) {
    throw new ProvisionError('The authenticated smoke profile did not match the dedicated active account');
  }
  console.log(created ? 'Created and verified the dedicated staging smoke account' :
    'Verified the existing dedicated staging smoke account; no registration needed');
}

try {
  await main();
} catch (error) {
  console.error(error instanceof ProvisionError ? error.message :
    'Could not provision the staging smoke account; check the target, configuration and connectivity');
  process.exitCode = 1;
}
