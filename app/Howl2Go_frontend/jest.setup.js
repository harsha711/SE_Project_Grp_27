// Learn more: https://github.com/testing-library/jest-dom
import '@testing-library/jest-dom'

// Mock Next.js Image component
jest.mock('next/image', () => ({
  __esModule: true,
  default: (props) => {
    // next/image-only props are not valid <img> attributes
    const imgProps = { ...props }
    delete imgProps.priority
    // Plain <img> stand-in for next/image in tests
    // eslint-disable-next-line jsx-a11y/alt-text, @next/next/no-img-element
    return <img {...imgProps} />
  },
}))

// Mock Next.js Link component
jest.mock('next/link', () => ({
  __esModule: true,
  default: ({ children, href }) => {
    return <a href={href}>{children}</a>
  },
}))

// Mock Framer Motion
jest.mock('framer-motion', () => {
  // Strip framer-motion-only props so they don't leak onto DOM elements
  const MOTION_PROPS = new Set([
    'initial',
    'animate',
    'exit',
    'variants',
    'transition',
    'whileHover',
    'whileTap',
    'whileFocus',
    'whileInView',
    'drag',
    'dragConstraints',
    'dragElastic',
    'dragMomentum',
    'layout',
    'layoutId',
    'style',
    'onAnimationStart',
    'onAnimationComplete',
  ])
  const removeMotionProps = (props) =>
    Object.fromEntries(
      Object.entries(props).filter(([key]) => !MOTION_PROPS.has(key))
    )

  return {
    motion: {
      div: ({ children, ...props }) => <div {...removeMotionProps(props)}>{children}</div>,
      span: ({ children, ...props }) => <span {...removeMotionProps(props)}>{children}</span>,
      button: ({ children, ...props }) => <button {...removeMotionProps(props)}>{children}</button>,
      p: ({ children, ...props }) => <p {...removeMotionProps(props)}>{children}</p>,
      h1: ({ children, ...props }) => <h1 {...removeMotionProps(props)}>{children}</h1>,
      header: ({ children, ...props }) => <header {...removeMotionProps(props)}>{children}</header>,
      section: ({ children, ...props }) => <section {...removeMotionProps(props)}>{children}</section>,
      svg: ({ children, ...props }) => <svg {...removeMotionProps(props)}>{children}</svg>,
      path: ({ children, ...props }) => <path {...removeMotionProps(props)}>{children}</path>,
    },
    AnimatePresence: ({ children }) => <>{children}</>,
  }
})

// Mock lucide-react icons
jest.mock('lucide-react', () => ({
  Search: () => <span data-testid="search-icon">Search Icon</span>,
  Menu: () => <span data-testid="menu-icon">Menu Icon</span>,
  ChevronLeft: () => <span data-testid="chevron-left-icon">ChevronLeft Icon</span>,
  ChevronRight: () => <span data-testid="chevron-right-icon">ChevronRight Icon</span>,
  ArrowLeft: () => <span data-testid="arrow-left-icon">ArrowLeft Icon</span>,
  User: () => <span data-testid="user-icon">User Icon</span>,
  ShoppingCart: () => <span data-testid="shopping-cart-icon">ShoppingCart Icon</span>,
  LogOut: () => <span data-testid="logout-icon">LogOut Icon</span>,
}))

// Mock useRouter
const mockPush = jest.fn()
const mockReplace = jest.fn()
jest.mock('next/navigation', () => ({
  useRouter: () => ({
    push: mockPush,
    replace: mockReplace,
    pathname: '/',
    query: {},
    asPath: '/',
  }),
  useSearchParams: () => ({
    get: jest.fn(() => null),
  }),
  usePathname: () => '/',
}))

// Make mock functions available globally for tests
global.mockRouterPush = mockPush
global.mockRouterReplace = mockReplace

// Mock window.matchMedia (API route tests run in the node environment, which has no window)
if (typeof window !== 'undefined') {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: jest.fn().mockImplementation(query => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: jest.fn(),
      removeListener: jest.fn(),
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      dispatchEvent: jest.fn(),
    })),
  })
}

// Mock IntersectionObserver
global.IntersectionObserver = class IntersectionObserver {
  constructor() {}
  disconnect() {}
  observe() {}
  takeRecords() {
    return []
  }
  unobserve() {}
}

// Mock fetch globally
global.fetch = jest.fn()
