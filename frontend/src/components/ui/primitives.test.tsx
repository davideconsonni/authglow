// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

import { Tabs, TabsList, TabsTrigger, TabsContent } from './tabs'
import { Button } from './Button'
import { IconButton } from './IconButton'
import { Input } from './Input'
import { Field } from './Field'
import { Loader } from './Loader'
import { SearchInput } from './SearchInput'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './Table'
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuCheckboxItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubTrigger,
  DropdownMenuSubContent,
} from './dropdown-menu'

// Radix overlay primitives rely on browser APIs jsdom does not implement.
vi.stubGlobal(
  'ResizeObserver',
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
)
Element.prototype.scrollIntoView = vi.fn()
Element.prototype.hasPointerCapture = vi.fn(() => false)
Element.prototype.setPointerCapture = vi.fn()
Element.prototype.releasePointerCapture = vi.fn()

describe('ui/tabs', () => {
  it('switches the visible panel', () => {
    render(
      <Tabs defaultValue="a">
        <TabsList>
          <TabsTrigger value="a">Tab A</TabsTrigger>
          <TabsTrigger value="b">Tab B</TabsTrigger>
        </TabsList>
        <TabsContent value="a">Panel A</TabsContent>
        <TabsContent value="b">Panel B</TabsContent>
      </Tabs>,
    )
    expect(screen.getByText('Panel A')).toBeInTheDocument()
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Tab B' }))
    expect(screen.getByText('Panel B')).toBeInTheDocument()
  })
})

describe('ui/dropdown-menu', () => {
  it('renders an open menu with items, groups and separators', () => {
    render(
      <DropdownMenu open>
        <DropdownMenuTrigger>Menu</DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuLabel>Label</DropdownMenuLabel>
          <DropdownMenuItem>Item</DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuCheckboxItem checked>Checkbox</DropdownMenuCheckboxItem>
          <DropdownMenuRadioGroup value="x">
            <DropdownMenuRadioItem value="x">Radio</DropdownMenuRadioItem>
          </DropdownMenuRadioGroup>
          <DropdownMenuSub>
            <DropdownMenuSubTrigger>Sub</DropdownMenuSubTrigger>
            <DropdownMenuSubContent>
              <DropdownMenuItem>Nested</DropdownMenuItem>
            </DropdownMenuSubContent>
          </DropdownMenuSub>
          <DropdownMenuShortcut>Ctrl K</DropdownMenuShortcut>
        </DropdownMenuContent>
      </DropdownMenu>,
    )
    expect(screen.getByText('Item')).toBeInTheDocument()
    expect(screen.getByText('Label')).toBeInTheDocument()
    expect(screen.getByText('Checkbox')).toBeInTheDocument()
    expect(screen.getByText('Radio')).toBeInTheDocument()
    expect(screen.getByText('Ctrl K')).toBeInTheDocument()
  })
})

describe('ui/Button', () => {
  it('applies the primary CTA classes and fires onClick', () => {
    const onClick = vi.fn()
    render(<Button onClick={onClick}>Save</Button>)
    const button = screen.getByRole('button', { name: 'Save' })
    expect(button.className).toContain('bg-gradient-cta')
    fireEvent.click(button)
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('disables the button and shows a spinner while loading', () => {
    const onClick = vi.fn()
    const { container } = render(
      <Button loading onClick={onClick}>
        Save
      </Button>,
    )
    const button = screen.getByRole('button', { name: 'Save' })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(container.querySelector('svg')?.getAttribute('class')).toContain('animate-spin')
    fireEvent.click(button)
    expect(onClick).not.toHaveBeenCalled()
  })
})

describe('ui/IconButton', () => {
  it('exposes the required accessible name and fires onClick', () => {
    const onClick = vi.fn()
    render(
      <IconButton aria-label="Delete user" variant="danger" onClick={onClick}>
        <span aria-hidden="true">x</span>
      </IconButton>,
    )
    const button = screen.getByRole('button', { name: 'Delete user' })
    expect(button.className).toContain('hover:text-semantic-error')
    fireEvent.click(button)
    expect(onClick).toHaveBeenCalledTimes(1)
  })
})

describe('ui/Input', () => {
  it('marks invalid inputs for assistive technology', () => {
    render(<Input aria-label="Email" invalid />)
    const input = screen.getByLabelText('Email')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input.className).toContain('border-semantic-error')
  })

  it('omits aria-invalid on valid inputs', () => {
    render(<Input aria-label="Email" />)
    expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid')
  })
})

describe('ui/Field', () => {
  it('renders the label, the hint and the linked control', () => {
    render(
      <Field label="Email" htmlFor="email" hint="We never share it">
        <Input id="email" />
      </Field>,
    )
    expect(screen.getByLabelText('Email')).toHaveAttribute('id', 'email')
    expect(screen.getByText('We never share it')).toBeInTheDocument()
  })

  it('replaces the hint with the validation message', () => {
    render(
      <Field label="Email" htmlFor="email" hint="Hint" error="Invalid email">
        <Input id="email" />
      </Field>,
    )
    expect(screen.queryByText('Hint')).not.toBeInTheDocument()
    const error = screen.getByRole('alert')
    expect(error).toHaveTextContent('Invalid email')
    expect(error).toHaveAttribute('id', 'email-error')
  })
})

describe('ui/Loader', () => {
  it('renders a centred status with the default accessible name', () => {
    render(<Loader />)
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument()
  })

  it('renders inline with a visible message', () => {
    render(<Loader inline message="Fetching users" />)
    const status = screen.getByRole('status', { name: 'Fetching users' })
    expect(status).toHaveTextContent('Fetching users')
    expect(status.querySelector('svg')?.getAttribute('class')).toContain('animate-spin')
  })
})

describe('ui/Table', () => {
  it('renders a semantic table inside the rounded container', () => {
    render(
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Email</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow>
            <TableCell>user@example.com</TableCell>
          </TableRow>
        </TableBody>
      </Table>,
    )
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Email' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'user@example.com' })).toBeInTheDocument()
  })
})

describe('ui/SearchInput', () => {
  it('forwards changes to the controlled input', () => {
    const onChange = vi.fn()
    render(<SearchInput value="" onChange={onChange} placeholder="Search users" />)
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'alice' } })
    expect(onChange).toHaveBeenCalledTimes(1)
  })

  it('shows the clear button only when there is a query and a handler', () => {
    const onClear = vi.fn()
    const { rerender } = render(<SearchInput value="alice" onChange={vi.fn()} onClear={onClear} />)
    fireEvent.click(screen.getByRole('button', { name: 'Clear search' }))
    expect(onClear).toHaveBeenCalledTimes(1)

    rerender(<SearchInput value="" onChange={vi.fn()} onClear={onClear} />)
    expect(screen.queryByRole('button', { name: 'Clear search' })).not.toBeInTheDocument()
  })
})
