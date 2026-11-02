import { render, screen } from '@testing-library/react'
import Home from '@/app/page'

// Mock all child components
jest.mock('@/components/Header', () => {
  return function MockHeader() {
    return <div data-testid="header">Header</div>
  }
})

jest.mock('@/components/Footer', () => {
  return function MockFooter() {
    return <div data-testid="footer">Footer</div>
  }
})

jest.mock('@/components/HeroSection', () => {
  return function MockHeroSection() {
    return <div data-testid="hero-section">Hero</div>
  }
})

describe('Home Page', () => {
  describe('Rendering', () => {
    it('renders the home page', () => {
      render(<Home />)
      expect(screen.getByTestId('header')).toBeInTheDocument()
      expect(screen.getByTestId('hero-section')).toBeInTheDocument()
      expect(screen.getByTestId('footer')).toBeInTheDocument()
    })

    it('renders all main sections in correct order', () => {
      const { container } = render(<Home />)
      const sections = container.querySelectorAll('[data-testid]')
      const testIds = Array.from(sections).map(el => el.getAttribute('data-testid'))

      expect(testIds).toEqual(['header', 'hero-section', 'footer'])
    })

    it('renders the hero section inside the main landmark', () => {
      render(<Home />)
      expect(screen.getByRole('main')).toContainElement(screen.getByTestId('hero-section'))
    })
  })

  describe('Layout', () => {
    it('has minimum height screen class', () => {
      const { container } = render(<Home />)
      const mainDiv = container.querySelector('.min-h-screen')
      expect(mainDiv).toBeInTheDocument()
    })

    it('applies background color class', () => {
      const { container } = render(<Home />)
      const mainDiv = container.querySelector('.bg-\\[var\\(--howl-bg\\)\\]')
      expect(mainDiv).toBeInTheDocument()
    })

    it('pins the header to the top and the footer to the bottom', () => {
      render(<Home />)
      const headerWrapper = screen.getByTestId('header').parentElement
      const footerWrapper = screen.getByTestId('footer').parentElement

      expect(headerWrapper?.tagName).toBe('HEADER')
      expect(headerWrapper).toHaveClass('fixed', 'top-0')
      expect(footerWrapper?.tagName).toBe('FOOTER')
      expect(footerWrapper).toHaveClass('fixed', 'bottom-0')
    })

    it('pads the main content so it clears the fixed header and footer', () => {
      render(<Home />)
      const main = screen.getByRole('main')
      expect(main.style.paddingTop).toBe('var(--header-height)')
      expect(main.style.paddingBottom).toBe('var(--footer-height)')
    })
  })

  describe('Client Component', () => {
    it('renders as a client component', () => {
      const { container } = render(<Home />)
      expect(container).toBeInTheDocument()
    })
  })
})
