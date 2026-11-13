import { authCookieOptions } from '@/lib/authCookies'

// jsdom has no Request; the helper only reads the URL and headers
const req = (url: string, headers: Record<string, string> = {}) =>
  ({ url, headers: new Headers(headers) }) as unknown as Request

describe('authCookieOptions', () => {
  test('is not Secure over plain HTTP, even behind the ingress', () => {
    expect(authCookieOptions(req('http://10.0.0.5/api/auth/login'), 60).secure).toBe(false)
    expect(authCookieOptions(req('http://frontend:3000/x', { 'x-forwarded-proto': 'http' }), 60).secure).toBe(false)
  })

  test('is Secure when the browser came over HTTPS', () => {
    expect(authCookieOptions(req('http://frontend:3000/x', { 'x-forwarded-proto': 'https' }), 60).secure).toBe(true)
    expect(authCookieOptions(req('http://frontend:3000/x', { 'x-forwarded-proto': 'https, http' }), 60).secure).toBe(true)
    expect(authCookieOptions(req('https://howl2go.test/x'), 60).secure).toBe(true)
  })

  test('reads the header case-insensitively and ignores an empty one', () => {
    expect(authCookieOptions(req('http://frontend:3000/x', { 'x-forwarded-proto': 'HTTPS' }), 60).secure).toBe(true)
    expect(authCookieOptions(req('https://howl2go.test/x', { 'x-forwarded-proto': '' }), 60).secure).toBe(true)
    expect(authCookieOptions(req('http://frontend:3000/x', { 'x-forwarded-proto': '' }), 60).secure).toBe(false)
  })

  test('keeps the other flags', () => {
    expect(authCookieOptions(req('http://a/x'), 60)).toEqual({ httpOnly: true, secure: false, sameSite: 'lax', path: '/', maxAge: 60 })
  })
})
