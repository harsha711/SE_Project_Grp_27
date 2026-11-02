import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import HeroSection from '@/components/HeroSection'
import type AnimatedHeadline from '@/components/AnimatedHeadline'
import type SearchBar from '@/components/SearchBar'
import type SearchResults from '@/components/SearchResults'

type AnimatedHeadlineProps = React.ComponentProps<typeof AnimatedHeadline>
type SearchBarProps = React.ComponentProps<typeof SearchBar>
type SearchResultsProps = React.ComponentProps<typeof SearchResults>

// Mock child components
jest.mock('@/components/AnimatedHeadline', () => {
  return function MockAnimatedHeadline({ isSearchFocused }: AnimatedHeadlineProps) {
    return <div data-testid="animated-headline">Headline {isSearchFocused ? 'Focused' : 'Normal'}</div>
  }
})

jest.mock('@/components/SearchBar', () => {
  return function MockSearchBar({
    isDemoMode,
    isSearchFocused,
    inputValue,
    typedText,
    onInputChange,
    onKeyDown,
    onSearchFocus,
    onSearchBlur,
  }: SearchBarProps) {
    return (
      <div data-testid="search-bar">
        <input
          data-testid="search-input"
          value={inputValue}
          onChange={(e) => onInputChange(e.target.value)}
          onKeyDown={onKeyDown}
          onFocus={onSearchFocus}
          onBlur={onSearchBlur}
          placeholder={isDemoMode ? 'Demo' : 'Live'}
        />
        <span data-testid="typed-text">{typedText}</span>
        <span data-testid="mode">{isDemoMode ? 'Demo' : 'Live'}</span>
        <span data-testid="focus-state">{isSearchFocused ? 'Focused' : 'Blurred'}</span>
      </div>
    )
  }
})

jest.mock('@/components/SearchResults', () => {
  return function MockSearchResults({
    isDemoMode,
    showDemoCards,
    showLiveResults,
    recommendations,
    onRecommendationClick,
  }: SearchResultsProps) {
    return (
      <div data-testid="search-results">
        <span data-testid="results-mode">{isDemoMode ? 'Demo' : 'Live'}</span>
        <span data-testid="results-demo-cards">{showDemoCards ? 'Showing' : 'Hidden'}</span>
        <span data-testid="results-live">{showLiveResults ? 'Showing' : 'Hidden'}</span>
        <ul>
          {recommendations.map((recommendation) => (
            <li key={recommendation} onClick={() => onRecommendationClick?.(recommendation)}>
              {recommendation}
            </li>
          ))}
        </ul>
      </div>
    )
  }
})

describe('HeroSection Component', () => {
  let mockPush: jest.Mock
  const mockOnSearchFocusChange = jest.fn()

  beforeEach(() => {
    jest.clearAllMocks()
    jest.useFakeTimers()
    mockPush = global.mockRouterPush as jest.Mock
    mockPush.mockClear()
  })

  afterEach(() => {
    act(() => jest.runOnlyPendingTimers())
    jest.useRealTimers()
  })

  describe('Initial State', () => {
    it('renders the hero section', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      expect(screen.getByTestId('animated-headline')).toBeInTheDocument()
      expect(screen.getByTestId('search-bar')).toBeInTheDocument()
    })

    it('does not show any results before the demo finishes typing', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      expect(screen.queryByTestId('search-results')).not.toBeInTheDocument()
    })

    it('renders without an onSearchFocusChange callback', () => {
      render(<HeroSection />)
      fireEvent.focus(screen.getByTestId('search-input'))
      expect(screen.getByTestId('mode')).toHaveTextContent('Live')
    })

    it('starts in demo mode', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      expect(screen.getByTestId('mode')).toHaveTextContent('Demo')
    })

    it('starts with search not focused', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      expect(screen.getByTestId('focus-state')).toHaveTextContent('Blurred')
    })

    it('starts with empty input value', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input') as HTMLInputElement
      expect(input.value).toBe('')
    })
  })

  describe('Demo Mode - Typewriter Effect', () => {
    it('cycles through typewriter text', async () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)

      // Fast-forward timers to trigger typewriter effect
      act(() => {
        jest.advanceTimersByTime(1000)
      })

      const typedText = screen.getByTestId('typed-text')
      // Text should have some content during typing
      await waitFor(() => {
        expect(typedText.textContent).not.toBe('')
      })
    })

    it('shows demo cards after typing completes', async () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)

      // Initial state - demo cards are not mounted yet
      expect(screen.queryByTestId('search-results')).not.toBeInTheDocument()

      // Fast-forward through typing "spicy ramen" (~1.2s) and the 450ms delay,
      // but not the 3.5s pause after which the next craving starts typing
      act(() => {
        jest.advanceTimersByTime(2000)
      })

      // Demo cards should now be showing
      await waitFor(() => {
        expect(screen.getByTestId('results-demo-cards')).toHaveTextContent('Showing')
      })
      expect(screen.getByTestId('results-mode')).toHaveTextContent('Demo')
    })
  })

  describe('Mode Switching', () => {
    it('switches to live mode when search is focused', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)

      expect(screen.getByTestId('mode')).toHaveTextContent('Live')
      expect(screen.getByTestId('focus-state')).toHaveTextContent('Focused')
    })

    it('shows live results when switching to live mode', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)

      expect(screen.getByTestId('results-live')).toHaveTextContent('Showing')
    })

    it('returns to demo mode when input is blurred and empty', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      // Focus and then blur
      fireEvent.focus(input)
      fireEvent.blur(input)

      expect(screen.getByTestId('mode')).toHaveTextContent('Demo')
      expect(screen.queryByTestId('search-results')).not.toBeInTheDocument()
    })

    it('does not return to demo mode when blurred with input value', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, 'pizza')
      fireEvent.blur(input)

      expect(screen.getByTestId('mode')).toHaveTextContent('Live')
    })

    it('calls onSearchFocusChange when focus state changes', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      expect(mockOnSearchFocusChange).toHaveBeenCalledWith(true)

      fireEvent.blur(input)
      expect(mockOnSearchFocusChange).toHaveBeenCalledWith(false)
    })
  })

  describe('User Input', () => {
    it('updates input value when user types', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, 'burger')

      expect(input).toHaveValue('burger')
    })

    it('shows the search recommendations in live mode', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      fireEvent.focus(screen.getByTestId('search-input'))

      expect(screen.getByTestId('results-mode')).toHaveTextContent('Live')
      expect(screen.getByText('high protein burger with low saturated fat')).toBeInTheDocument()
      expect(
        screen.getByText('meal with less than 600 calories and over 30g of protein')
      ).toBeInTheDocument()
      expect(screen.getByText('high protein salad')).toBeInTheDocument()
    })

    it('navigates to the search page when a recommendation is clicked', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      fireEvent.focus(screen.getByTestId('search-input'))

      fireEvent.click(screen.getByText('high protein salad'))

      expect(mockPush).toHaveBeenCalledWith('/search?q=high%20protein%20salad')
    })
  })

  describe('Keyboard Navigation', () => {
    it('navigates to search page on Enter key with query', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, 'pizza')
      fireEvent.keyDown(input, { key: 'Enter' })

      expect(mockPush).toHaveBeenCalledWith('/search?q=pizza')
    })

    it('does not navigate on Enter with empty query', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      fireEvent.keyDown(input, { key: 'Enter' })

      expect(mockPush).not.toHaveBeenCalled()
    })

    it('trims whitespace from query before navigation', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, '  burger  ')
      fireEvent.keyDown(input, { key: 'Enter' })

      expect(mockPush).toHaveBeenCalledWith('/search?q=burger')
    })

    it('encodes special characters in URL', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, 'mac & cheese')
      fireEvent.keyDown(input, { key: 'Enter' })

      expect(mockPush).toHaveBeenCalledWith('/search?q=mac%20%26%20cheese')
    })

    it('returns to demo mode on Escape with empty input', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      expect(screen.getByTestId('mode')).toHaveTextContent('Live')

      fireEvent.keyDown(input, { key: 'Escape' })

      expect(screen.getByTestId('mode')).toHaveTextContent('Demo')
      expect(screen.getByTestId('focus-state')).toHaveTextContent('Blurred')
    })

    it('does not return to demo mode on Escape with input value', async () => {
      const user = userEvent.setup({ delay: null })
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const input = screen.getByTestId('search-input')

      fireEvent.focus(input)
      await user.type(input, 'pizza')
      fireEvent.keyDown(input, { key: 'Escape' })

      expect(screen.getByTestId('mode')).toHaveTextContent('Live')
    })
  })

  describe('Component Structure', () => {
    it('renders within a section element', () => {
      const { container } = render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      const section = container.querySelector('section')
      expect(section).toBeInTheDocument()
    })

    it('renders all three main child components', () => {
      render(<HeroSection onSearchFocusChange={mockOnSearchFocusChange} />)
      fireEvent.focus(screen.getByTestId('search-input'))
      expect(screen.getByTestId('animated-headline')).toBeInTheDocument()
      expect(screen.getByTestId('search-bar')).toBeInTheDocument()
      expect(screen.getByTestId('search-results')).toBeInTheDocument()
    })
  })
})
