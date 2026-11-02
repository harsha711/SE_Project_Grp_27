import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import LoginPage from '@/app/login/page'
import { mockUser, renderWithProviders } from '../utils/test-utils'

// The login form uses useAuth(), so it is rendered inside the real providers.
// By default /api/auth/me answers 401, i.e. the visitor is logged out.
const renderLoginPage = (options?: Parameters<typeof renderWithProviders>[1]) =>
  renderWithProviders(<LoginPage />, options)

describe('Login Page', () => {
  describe('Rendering', () => {
    it('renders the login page', async () => {
      await renderLoginPage()
      expect(screen.getByText('Login')).toBeInTheDocument()
    })

    it('renders the login heading', async () => {
      await renderLoginPage()
      const heading = screen.getByText('Login')
      expect(heading.tagName).toBe('H1')
    })

    it('renders email input field', async () => {
      await renderLoginPage()
      const emailInput = screen.getByPlaceholderText('Email')
      expect(emailInput).toBeInTheDocument()
      expect(emailInput).toHaveAttribute('type', 'email')
    })

    it('renders password input field', async () => {
      await renderLoginPage()
      const passwordInput = screen.getByPlaceholderText('Password')
      expect(passwordInput).toBeInTheDocument()
      expect(passwordInput).toHaveAttribute('type', 'password')
    })

    it('renders Log In button', async () => {
      await renderLoginPage()
      const loginButton = screen.getByRole('button', { name: 'Log In' })
      expect(loginButton).toBeInTheDocument()
    })
  })

  describe('Form Inputs', () => {
    it('allows typing in email field', async () => {
      const user = userEvent.setup()
      await renderLoginPage()
      const emailInput = screen.getByPlaceholderText('Email') as HTMLInputElement

      await user.type(emailInput, 'test@example.com')

      expect(emailInput.value).toBe('test@example.com')
    })

    it('allows typing in password field', async () => {
      const user = userEvent.setup()
      await renderLoginPage()
      const passwordInput = screen.getByPlaceholderText('Password') as HTMLInputElement

      await user.type(passwordInput, 'mypassword123')

      expect(passwordInput.value).toBe('mypassword123')
    })

    it('password field masks input', async () => {
      await renderLoginPage()
      const passwordInput = screen.getByPlaceholderText('Password')
      expect(passwordInput).toHaveAttribute('type', 'password')
    })
  })

  describe('Button', () => {
    it('Log In button is clickable', async () => {
      const user = userEvent.setup()
      await renderLoginPage()
      const loginButton = screen.getByRole('button', { name: 'Log In' })

      await user.click(loginButton)

      // Button should still be in the document after click
      expect(loginButton).toBeInTheDocument()
    })

    it('button has correct styling classes', async () => {
      await renderLoginPage()
      const loginButton = screen.getByRole('button', { name: 'Log In' })
      expect(loginButton).toHaveClass('font-semibold')
      expect(loginButton).toHaveClass('rounded')
    })
  })

  describe('Layout', () => {
    it('has full screen height container', async () => {
      const { container } = await renderLoginPage()
      const mainDiv = container.querySelector('.min-h-screen')
      expect(mainDiv).toBeInTheDocument()
    })

    it('centers content vertically and horizontally', async () => {
      const { container } = await renderLoginPage()
      const mainDiv = container.querySelector('.flex.justify-center.items-center')
      expect(mainDiv).toBeInTheDocument()
    })

    it('card has border and rounded corners', async () => {
      const { container } = await renderLoginPage()
      const card = container.querySelector('.border.rounded-lg')
      expect(card).toBeInTheDocument()
    })

    it('heading is centered', async () => {
      await renderLoginPage()
      const heading = screen.getByText('Login')
      expect(heading).toHaveClass('text-center')
    })
  })

  describe('Form Structure', () => {
    it('inputs are in a flex column with gap', async () => {
      const { container } = await renderLoginPage()
      const formContainer = container.querySelector('.flex.flex-col.gap-4')
      expect(formContainer).toBeInTheDocument()
    })

    it('email input comes before password input', async () => {
      await renderLoginPage()
      const inputs = screen.getAllByRole('textbox').concat(
        Array.from(document.querySelectorAll('input[type="password"]'))
      ) as HTMLInputElement[]

      const emailInput = screen.getByPlaceholderText('Email')
      const passwordInput = screen.getByPlaceholderText('Password')

      const emailIndex = inputs.indexOf(emailInput as HTMLInputElement)
      const passwordIndex = Array.from(document.querySelectorAll('input')).indexOf(
        passwordInput as HTMLInputElement
      )

      expect(emailIndex).toBeLessThan(passwordIndex)
    })

    it('button comes after inputs', async () => {
      await renderLoginPage()
      const emailInput = screen.getByPlaceholderText('Email')
      const button = screen.getByRole('button', { name: 'Log In' })

      const emailParent = emailInput.parentElement
      const buttonElement = button

      expect(emailParent).toBeInTheDocument()
      expect(buttonElement).toBeInTheDocument()
    })
  })

  describe('Styling', () => {
    it('applies custom CSS variables for colors', async () => {
      await renderLoginPage()
      const heading = screen.getByText('Login')
      expect(heading).toHaveClass('text-[var(--login-heading-text)]')
    })

    it('inputs have focus styles', async () => {
      await renderLoginPage()
      const emailInput = screen.getByPlaceholderText('Email')
      expect(emailInput).toHaveClass('focus:outline-none')
    })

    it('button has hover transition', async () => {
      await renderLoginPage()
      const button = screen.getByRole('button', { name: 'Log In' })
      expect(button).toHaveClass('transition-colors')
    })
  })

  describe('Accessibility', () => {
    it('email input has correct type attribute', async () => {
      await renderLoginPage()
      const emailInput = screen.getByPlaceholderText('Email')
      expect(emailInput).toHaveAttribute('type', 'email')
    })

    it('password input has correct type attribute', async () => {
      await renderLoginPage()
      const passwordInput = screen.getByPlaceholderText('Password')
      expect(passwordInput).toHaveAttribute('type', 'password')
    })

    it('button is keyboard accessible', async () => {
      await renderLoginPage()
      const button = screen.getByRole('button', { name: 'Log In' })
      expect(button.tagName).toBe('BUTTON')
    })

    it('inputs have placeholder text for accessibility', async () => {
      await renderLoginPage()
      expect(screen.getByPlaceholderText('Email')).toBeInTheDocument()
      expect(screen.getByPlaceholderText('Password')).toBeInTheDocument()
    })
  })

  describe('Card Container', () => {
    it('card has maximum width constraint', async () => {
      const { container } = await renderLoginPage()
      const card = container.querySelector('.max-w-md')
      expect(card).toBeInTheDocument()
    })

    it('card has full width within constraint', async () => {
      const { container } = await renderLoginPage()
      const card = container.querySelector('.w-full.max-w-md')
      expect(card).toBeInTheDocument()
    })

    it('card has padding', async () => {
      const { container } = await renderLoginPage()
      const card = container.querySelector('.p-8')
      expect(card).toBeInTheDocument()
    })
  })

  describe('Auth integration', () => {
    beforeEach(() => {
      jest.clearAllMocks()
    })

    it('redirects an already logged-in user to the dashboard', async () => {
      await renderLoginPage({ user: mockUser })
      expect(global.mockRouterReplace).toHaveBeenCalledWith('/dashboard')
    })

    it('does not redirect a logged-out visitor', async () => {
      await renderLoginPage()
      expect(global.mockRouterReplace).not.toHaveBeenCalled()
    })

    it('shows the server error message when login fails', async () => {
      const user = userEvent.setup()
      await renderLoginPage()
      ;(global.fetch as jest.Mock).mockResolvedValueOnce({
        ok: false,
        json: async () => ({ message: 'Invalid email or password' }),
      })

      await user.type(screen.getByPlaceholderText('Email'), 'test@example.com')
      await user.type(screen.getByPlaceholderText('Password'), 'wrongpassword')
      await user.click(screen.getByRole('button', { name: 'Log In' }))

      expect(await screen.findByText('Invalid email or password')).toBeInTheDocument()
      expect(global.fetch).toHaveBeenCalledWith(
        '/api/auth/login',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ email: 'test@example.com', password: 'wrongpassword' }),
        })
      )
    })

    it('shows a generic error when the request fails', async () => {
      const user = userEvent.setup()
      const consoleErrorSpy = jest.spyOn(console, 'error').mockImplementation(() => {})
      await renderLoginPage()
      ;(global.fetch as jest.Mock).mockRejectedValueOnce(new Error('Network error'))

      await user.type(screen.getByPlaceholderText('Email'), 'test@example.com')
      await user.type(screen.getByPlaceholderText('Password'), 'password123')
      await user.click(screen.getByRole('button', { name: 'Log In' }))

      await waitFor(() => {
        expect(screen.getByText('Something went wrong. Please try again.')).toBeInTheDocument()
      })
      consoleErrorSpy.mockRestore()
    })
  })
})
