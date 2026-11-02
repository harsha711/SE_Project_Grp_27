import { render, screen } from '@testing-library/react'
import Footer from '@/components/Footer'

describe('Footer Component', () => {
  it('renders the footer component', () => {
    render(<Footer />)
    const footer = screen.getByRole('contentinfo')
    expect(footer).toBeInTheDocument()
  })

  it('has vertical padding and sticks to the bottom of the page', () => {
    render(<Footer />)
    const footer = screen.getByRole('contentinfo')
    expect(footer).toHaveClass('py-4', 'mt-auto')
  })

  it('links to the GitHub repository', () => {
    render(<Footer />)
    expect(screen.getByText('GitHub').closest('a')).toHaveAttribute(
      'href',
      'https://github.com/hpuvvad_ncstate/CSC-519-Project-HOWL2GO'
    )
  })

  it('renders without errors', () => {
    const { container } = render(<Footer />)
    expect(container).toBeInTheDocument()
  })
})
