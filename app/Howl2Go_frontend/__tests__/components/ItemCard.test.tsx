import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ItemCard from '@/components/ItemCard'
import { CART_STORAGE_KEY, mockUser, renderWithProviders } from '../utils/test-utils'
import type { CartItem } from '@/types/cart'

// ItemCard reads useAuth() and useCart(), so it is rendered inside the real
// providers. Logged out by default; pass { user } to log in.
type ItemCardProps = React.ComponentProps<typeof ItemCard>

const renderItemCard = (
  props: Partial<ItemCardProps> = {},
  options?: Parameters<typeof renderWithProviders>[1]
) => renderWithProviders(<ItemCard {...defaultProps} {...props} />, options)

const defaultProps: ItemCardProps = {
  restaurant: "McDonald's",
  item: 'Big Mac',
  calories: 550,
  index: 0,
}

const FALLBACK_LOGO = '/fast-food-svgrepo-com.svg'

const savedCart = (): CartItem[] =>
  JSON.parse(localStorage.getItem(CART_STORAGE_KEY) ?? '[]')

describe('ItemCard Component', () => {
  beforeEach(() => {
    jest.clearAllMocks()
  })

  describe('Rendering', () => {
    it('renders the item card', async () => {
      await renderItemCard()
      expect(screen.getByText('Big Mac')).toBeInTheDocument()
    })

    it('displays restaurant name', async () => {
      await renderItemCard()
      expect(screen.getByText("McDonald's")).toBeInTheDocument()
    })

    it('displays calories', async () => {
      await renderItemCard()
      expect(screen.getByText('550 cal')).toBeInTheDocument()
    })

    it('renders item name as heading', async () => {
      await renderItemCard()
      const heading = screen.getByText('Big Mac')
      expect(heading.tagName).toBe('H3')
    })

    it('displays a placeholder price when no price is given', async () => {
      await renderItemCard()
      expect(screen.getByText('$—')).toBeInTheDocument()
    })

    it('displays the price formatted to two decimals', async () => {
      await renderItemCard({ price: 5.5 })
      expect(screen.getByText('$5.50')).toBeInTheDocument()
    })
  })

  describe('Restaurant Logo', () => {
    it.each([
      ["McDonald's", '/mcdonalds-5.svg'],
      ['McDonald’s', '/mcdonalds-5.svg'],
      ['Burger King', '/burger-king-4.svg'],
      ["Wendy's", '/wendys-logo-1.svg'],
      ['KFC', '/kfc-4.svg'],
      ['Kentucky Fried Chicken', '/kfc-4.svg'],
      ['Taco Bell', '/taco-bell-1.svg'],
      ['Unknown Restaurant', FALLBACK_LOGO],
    ])('renders the right logo for %s', async (restaurant, expected) => {
      await renderItemCard({ restaurant })
      const logo = screen.getByAltText(`${restaurant} logo`)
      expect(logo).toHaveAttribute('src', expected)
    })
  })

  describe('Add Button', () => {
    it('renders an Add button', async () => {
      await renderItemCard()
      expect(screen.getByRole('button', { name: 'Add' })).toBeInTheDocument()
    })

    it('redirects a logged-out user to login instead of adding to cart', async () => {
      const user = userEvent.setup()
      await renderItemCard()

      await user.click(screen.getByRole('button', { name: 'Add' }))

      expect(global.mockRouterPush).toHaveBeenCalledWith(
        `/login?returnUrl=${encodeURIComponent('/')}`
      )
      expect(savedCart()).toHaveLength(0)
    })

    it('adds the item to the cart for a logged-in user', async () => {
      const user = userEvent.setup()
      const logSpy = jest.spyOn(console, 'log').mockImplementation(() => {})
      await renderItemCard({ price: 5.99 }, { user: mockUser })

      await user.click(screen.getByRole('button', { name: 'Add' }))

      expect(global.mockRouterPush).not.toHaveBeenCalled()
      const cart = savedCart()
      expect(cart).toHaveLength(1)
      expect(cart[0].foodItem).toMatchObject({ restaurant: "McDonald's", item: 'Big Mac', calories: 550 })
      expect(cart[0].quantity).toBe(1)
      logSpy.mockRestore()
    })

    it('calls a custom onAdd handler instead of the default behaviour', async () => {
      const user = userEvent.setup()
      const onAdd = jest.fn()
      await renderItemCard({ onAdd })

      await user.click(screen.getByRole('button', { name: 'Add' }))

      expect(onAdd).toHaveBeenCalledWith(
        expect.objectContaining({ restaurant: "McDonald's", item: 'Big Mac', calories: 550 })
      )
      expect(global.mockRouterPush).not.toHaveBeenCalled()
    })

    it('labels the button "Add to Today" in the dashboard variant', async () => {
      await renderItemCard({ variant: 'dashboard' })
      expect(screen.getByRole('button', { name: 'Add to Today' })).toBeInTheDocument()
    })
  })

  describe('Details Button', () => {
    it('toggles the nutrition details', async () => {
      const user = userEvent.setup()
      await renderItemCard({ protein: 25, carbs: 45 })

      expect(screen.queryByText('Nutrition Details:')).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Details' }))
      expect(screen.getByText('Nutrition Details:')).toBeInTheDocument()
      expect(screen.getByText('Protein: 25g')).toBeInTheDocument()
      expect(screen.getByText('Carbs: 45g')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Hide' }))
      expect(screen.queryByText('Nutrition Details:')).not.toBeInTheDocument()
    })
  })

  describe('Different Props', () => {
    it('handles different calorie values', async () => {
      await renderItemCard({ calories: 1000 })
      expect(screen.getByText('1000 cal')).toBeInTheDocument()
    })

    it('handles zero calories', async () => {
      await renderItemCard({ calories: 0 })
      expect(screen.getByText('0 cal')).toBeInTheDocument()
    })

    it('handles different index for animation delay', async () => {
      const { rerender } = await renderItemCard({ index: 0 })
      expect(screen.getByText('Big Mac')).toBeInTheDocument()

      rerender(<ItemCard {...defaultProps} index={5} />)
      expect(screen.getByText('Big Mac')).toBeInTheDocument()
    })
  })

  describe('Card Structure', () => {
    it('has header with logo and price', async () => {
      await renderItemCard()
      expect(screen.getByAltText("McDonald's logo")).toBeInTheDocument()
      expect(screen.getByText('$—')).toBeInTheDocument()
    })

    it('has nutrition info section with calories', async () => {
      await renderItemCard()
      expect(screen.getByText('550 cal')).toBeInTheDocument()
    })

    it('has footer with Details and Add buttons', async () => {
      await renderItemCard()
      expect(screen.getByRole('button', { name: 'Details' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Add' })).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has proper image alt text', async () => {
      await renderItemCard()
      expect(screen.getByAltText("McDonald's logo")).toBeInTheDocument()
    })

    it('button is keyboard accessible', async () => {
      await renderItemCard()
      const button = screen.getByRole('button', { name: 'Add' })
      expect(button.tagName).toBe('BUTTON')
    })
  })
})
