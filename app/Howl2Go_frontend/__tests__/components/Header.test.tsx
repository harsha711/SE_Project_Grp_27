import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Header from '@/components/Header'
import {
  CART_STORAGE_KEY,
  mockUser,
  renderWithProviders,
  sampleCartItems,
} from '../utils/test-utils'

// Header reads useAuth() and useCart(), so it is rendered inside the real
// providers. Logged out by default; pass { user } to log in.
const renderHeader = (options?: Parameters<typeof renderWithProviders>[1]) =>
  renderWithProviders(<Header />, options)

describe('Header Component', () => {
  beforeEach(() => {
    jest.clearAllMocks()
  })

  it('renders the header component', async () => {
    await renderHeader()
    expect(screen.getByRole('banner')).toBeInTheDocument()
  })

  it('renders the Howl2Go logo', async () => {
    await renderHeader()
    const logo = screen.getByAltText('Howl2Go Logo')
    expect(logo).toBeInTheDocument()
    expect(logo).toHaveAttribute('src', '/Howl2go_orange_logo_transparent.png')
  })

  it('renders About link', async () => {
    await renderHeader()
    const aboutLink = screen.getByText('About')
    expect(aboutLink).toHaveAttribute('href', '/about')
  })

  it('has correct navigation structure', async () => {
    await renderHeader()
    expect(screen.getByRole('navigation')).toBeInTheDocument()
  })

  it('logo is wrapped in a link to home page', async () => {
    await renderHeader()
    const logoLink = screen.getByAltText('Howl2Go Logo').closest('a')
    expect(logoLink).toHaveAttribute('href', '/')
  })

  describe('when logged out', () => {
    it('renders Log In link', async () => {
      await renderHeader()
      const loginLink = screen.getByText('Log In')
      expect(loginLink).toHaveAttribute('href', '/login')
    })

    it('renders Dashboard link', async () => {
      await renderHeader()
      const dashboardLink = screen.getByText('Dashboard')
      expect(dashboardLink).toHaveAttribute('href', '/dashboard')
    })

    it('does not show the cart or user menu', async () => {
      await renderHeader()
      expect(screen.queryByTestId('shopping-cart-icon')).not.toBeInTheDocument()
      expect(screen.queryByText(mockUser.name)).not.toBeInTheDocument()
    })
  })

  describe('when logged in', () => {
    it('shows the user name instead of the Log In link', async () => {
      await renderHeader({ user: mockUser })
      expect(screen.getByText(mockUser.name)).toBeInTheDocument()
      expect(screen.queryByText('Log In')).not.toBeInTheDocument()
    })

    it('links to the dashboard and the cart', async () => {
      await renderHeader({ user: mockUser })
      expect(screen.getByText('Dashboard')).toHaveAttribute('href', '/dashboard')
      expect(screen.getByTestId('shopping-cart-icon').closest('a')).toHaveAttribute(
        'href',
        '/cart'
      )
    })

    it('shows the number of items in the cart', async () => {
      // sampleCartItems: 2 Big Macs + 1 chicken + 1 yogurt = 4 items
      await renderHeader({ user: mockUser, cartItems: sampleCartItems })
      expect(screen.getByText('4')).toBeInTheDocument()
    })

    it('hides the cart badge when the cart is empty', async () => {
      await renderHeader({ user: mockUser })
      const cartLink = screen.getByTestId('shopping-cart-icon').closest('a')
      expect(cartLink).toHaveTextContent(/^ShoppingCart Icon$/)
    })

    it('logs out from the user menu', async () => {
      const user = userEvent.setup()
      await renderHeader({ user: mockUser, cartItems: sampleCartItems })

      expect(screen.queryByText('Logout')).not.toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: /Jane Doe/ }))
      await user.click(screen.getByRole('button', { name: /Logout/ }))

      expect(global.fetch).toHaveBeenCalledWith(
        '/api/auth/logout',
        expect.objectContaining({ method: 'POST' })
      )
      // logout clears the persisted cart
      expect(localStorage.getItem(CART_STORAGE_KEY)).toBeNull()
      expect(await screen.findByText('Log In')).toBeInTheDocument()
    })
  })
})
