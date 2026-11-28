/**
 * @jest-environment node
 */
// node, not jsdom: the routes need the real Request and Response
import { POST as login } from '@/app/api/auth/login/route'
import { POST as register } from '@/app/api/auth/register/route'
import { POST as recommend } from '@/app/api/food/recommend/route'

jest.mock('next/headers', () => ({ cookies: jest.fn() }))

const routes = { login, register, recommend }
const post = (body: string) =>
  new Request('http://frontend:3000/api/x', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })

const fetchMock = jest.fn()
const realFetch = global.fetch
beforeEach(() => {
  fetchMock.mockReset()
  global.fetch = fetchMock
})
afterAll(() => {
  global.fetch = realFetch
})

describe.each(Object.entries(routes))('%s route', (_name, route) => {
  test.each([
    ['malformed JSON', '{"email": '],
    ['an empty body', ''],
    ['null', 'null'],
    ['an array', '[]'],
    ['a string', '"text"'],
  ])('returns 400 for %s without calling the backend', async (_case, body) => {
    const res = await route(post(body))
    expect(res.status).toBe(400)
    expect(await res.json()).toEqual({ success: false, message: 'Request body must be a JSON object' })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

test('a valid body still reaches the backend', async () => {
  fetchMock.mockResolvedValue(Response.json({ success: true, results: [] }))
  const res = await recommend(post('{"query": "burger"}'))
  expect(res.status).toBe(200)
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ query: 'burger' })
})
