/**
 * Shared render helper that mounts components inside the real AuthProvider
 * and CartProvider, mirroring app/layout.tsx.
 *
 * - Auth: AuthProvider loads the current user via GET /api/auth/me. The helper
 *   routes that request on the global fetch mock (see jest.setup.js) so the
 *   provider sees `user` (or a 401 when `user` is null). Every other request is
 *   passed through to whatever implementation the test configured.
 *   Note: responses queued with `mockResolvedValueOnce` take precedence over
 *   the routing, so queue them *after* rendering.
 * - Cart: CartProvider hydrates from localStorage, so `cartItems` are seeded
 *   there before rendering (and the key is cleared otherwise).
 *
 * The render is wrapped in an async act() so the auth request has resolved
 * and the cart has hydrated by the time the returned promise settles.
 *
 * This directory is excluded from test discovery in jest.config.mjs.
 */
import React from 'react'
import { act, render, type RenderOptions, type RenderResult } from '@testing-library/react'
import { AuthProvider } from '@/context/AuthContext'
import { CartProvider } from '@/context/CartContext'
import type { CartItem } from '@/types/cart'
import type { UserProfile } from '@/types/user'

export const CART_STORAGE_KEY = 'howl2go_cart'

export const mockUser: UserProfile = {
  name: 'Jane Doe',
  email: 'jane@example.com',
  dailyGoal: 2000,
}

/** Cart contents used by the cart page tests: 4 items, $24.42 subtotal. */
export const sampleCartItems: CartItem[] = [
  {
    id: 'cart-big-mac',
    foodItem: { restaurant: "McDonald's", item: 'Big Mac', calories: 563, protein: 25 },
    quantity: 2,
    addedAt: new Date('2025-01-01T12:00:00Z'),
    price: 5.99,
  },
  {
    id: 'cart-chicken',
    foodItem: { restaurant: 'Subway', item: 'Grilled Chicken Breast', calories: 165, protein: 31 },
    quantity: 1,
    addedAt: new Date('2025-01-01T12:01:00Z'),
    price: 7.49,
  },
  {
    id: 'cart-yogurt',
    foodItem: { restaurant: 'Starbucks', item: 'Greek Yogurt Parfait', calories: 150, protein: 20 },
    quantity: 1,
    addedAt: new Date('2025-01-01T12:02:00Z'),
    price: 4.95,
  },
]

type FetchArgs = Parameters<typeof fetch>
type FetchImpl = (...args: FetchArgs) => ReturnType<typeof fetch> | undefined

let currentUser: UserProfile | null = null
let passthrough: FetchImpl | undefined

const requestUrl = (input: FetchArgs[0]): string =>
  typeof input === 'string' ? input : input instanceof URL ? input.href : input.url

const routedFetch: FetchImpl = (input, init) => {
  if (requestUrl(input) === '/api/auth/me') {
    const body = currentUser
      ? { success: true, data: { user: currentUser } }
      : { success: false, message: 'Not authenticated' }
    return Promise.resolve({
      ok: currentUser !== null,
      status: currentUser ? 200 : 401,
      json: async () => body,
    } as Response)
  }
  return passthrough?.(input, init)
}

function routeAuthRequests(user: UserProfile | null) {
  currentUser = user
  const fetchMock = global.fetch as jest.Mock
  const current = fetchMock.getMockImplementation()
  if (current !== routedFetch) {
    passthrough = current
    fetchMock.mockImplementation(routedFetch)
  }
}

function seedCart(cartItems: CartItem[] | undefined) {
  if (cartItems) {
    localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(cartItems))
  } else {
    localStorage.removeItem(CART_STORAGE_KEY)
  }
}

function AllProviders({ children }: { children: React.ReactNode }) {
  return (
    <AuthProvider>
      <CartProvider>{children}</CartProvider>
    </AuthProvider>
  )
}

export interface ProviderOptions extends Omit<RenderOptions, 'wrapper'> {
  /** Logged-in user returned by /api/auth/me; null (default) means logged out. */
  user?: UserProfile | null
  /** Items to pre-load into the cart; omitted means an empty cart. */
  cartItems?: CartItem[]
}

export async function renderWithProviders(
  ui: React.ReactElement,
  { user = null, cartItems, ...renderOptions }: ProviderOptions = {}
): Promise<RenderResult> {
  routeAuthRequests(user)
  seedCart(cartItems)

  let result: RenderResult | undefined
  await act(async () => {
    result = render(ui, { wrapper: AllProviders, ...renderOptions })
  })
  return result as RenderResult
}

/**
 * jsdom cannot navigate, so assigning `window.location.href` to another page
 * reports a "Not implemented: navigation" error instead (and `window.location`
 * cannot be redefined in the Jest 30 jsdom environment). Use this with a
 * console.error spy to assert that a full-page redirect was attempted.
 */
export function navigationAttempted(consoleErrorSpy: jest.SpyInstance): boolean {
  return consoleErrorSpy.mock.calls.some(([first]) =>
    String(first instanceof Error ? first.message : first).includes(
      'Not implemented: navigation'
    )
  )
}
