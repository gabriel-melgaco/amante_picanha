import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { HomeContentEditorProvider } from '../components/HomeContentEditor.jsx'
import { CartProvider } from '../lib/CartContext.jsx'
import {
  DEFAULT_HOME_CONTENT,
  HOME_CONTENT_KEYS,
} from '../lib/homeContent.js'
import HomePage from './HomePage.jsx'

vi.mock('../components/KnifeScene.jsx', async () => {
  const React = await import('react')
  return {
    default: function MockKnifeScene({ onReady }) {
      React.useEffect(() => { onReady() }, [onReady])
      return null
    },
  }
})

function listingProduct(overrides = {}) {
  return {
    id: 1,
    slug: 'faca-a',
    name: 'Faca A',
    detail: '1 opção',
    price: '100.00',
    image: null,
    category: 'facas',
    listing: true,
    featured: false,
    sortOrder: 1,
    soldOut: false,
    variantCount: 1,
    discountPercent: null,
    basePrice: null,
    ...overrides,
  }
}

const products = [
  listingProduct(),
  listingProduct({
    id: 2,
    slug: 'faca-b',
    name: 'Faca B',
    price: '200.00',
    sortOrder: 2,
  }),
]

const categories = [
  { id: 1, name: 'Facas', slug: 'facas', parent_id: null, path: 'Facas' },
]

function renderHome(homeContent) {
  const homeProducts = [
    listingProduct({
      id: 9,
      slug: 'faca-destaque',
      name: 'Faca Destaque',
      featured: true,
    }),
  ]
  return render(
    <MemoryRouter>
      <CartProvider products={homeProducts} productsLoaded>
        <HomePage
          products={homeProducts}
          status="success"
          retry={() => {}}
          search={null}
          categories={categories}
          categoriesStatus="success"
          retryCategories={() => {}}
          homeContent={homeContent}
        />
      </CartProvider>
    </MemoryRouter>,
  )
}

function renderEditableHome(homeContent, overrides = {}) {
  const content = homeContent ?? DEFAULT_HOME_CONTENT
  const saveFields = overrides.saveFields ?? vi.fn()
  const reload = overrides.reload ?? vi.fn()
  const onSessionExpired = overrides.onSessionExpired ?? vi.fn()
  const homeProducts = overrides.products ?? [
    listingProduct({
      id: 9,
      slug: 'faca-destaque',
      name: 'Faca Destaque',
      featured: true,
    }),
  ]
  const view = render(
    <MemoryRouter>
      <CartProvider products={homeProducts} productsLoaded>
        <HomeContentEditorProvider
          canEdit={overrides.canEdit ?? false}
          version={overrides.version ?? null}
          status={overrides.status ?? 'success'}
          errorKind={overrides.errorKind ?? null}
          saving={overrides.saving ?? false}
          content={content}
          saveFields={saveFields}
          reload={reload}
          onSessionExpired={onSessionExpired}
        >
          <HomePage
            products={homeProducts}
            status="success"
            retry={() => {}}
            search={null}
            categories={categories}
            categoriesStatus="success"
            retryCategories={() => {}}
            homeContent={content}
          />
        </HomeContentEditorProvider>
      </CartProvider>
    </MemoryRouter>,
  )
  return {
    ...view,
    user: userEvent.setup(),
    saveFields,
    reload,
    onSessionExpired,
  }
}

describe('HomePage', () => {
  it('returns to the exact listing card indicated by the detail back state', async () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    try {
      render(
        <MemoryRouter
          initialEntries={[{
            pathname: '/',
            hash: '#facas',
            state: {
              catalogHit: { slug: 'facas', productSlug: 'faca-b' },
            },
          }]}
        >
          <CartProvider products={products} productsLoaded>
            <HomePage
              products={products}
              status="success"
              retry={() => {}}
              search={null}
              categories={categories}
              categoriesStatus="success"
              retryCategories={() => {}}
            />
          </CartProvider>
        </MemoryRouter>,
      )

      await waitFor(() => {
        expect(screen.getByText('2 de 2')).toBeInTheDocument()
      })
      expect(screen.getAllByRole('article')[1]).toHaveAttribute(
        'data-position',
        'center',
      )
      expect(scrollIntoView).toHaveBeenCalled()
    } finally {
      delete Element.prototype.scrollIntoView
    }
  })

  it('renders custom home texts from the provided content', () => {
    const content = {
      ...DEFAULT_HOME_CONTENT,
      hero_eyebrow: 'Topo novo',
      hero_title_line1: 'Linha 1',
      hero_title_line2: 'Linha 2',
      cut_title: 'Título do corte',
      scroll_cue: 'Desça',
      featured_title: 'Selecionados',
      collection_note: 'Nota nova',
      custom_order_title: 'Título CTA',
      custom_order_body: 'Texto CTA',
      custom_order_cta_label: 'Botão CTA',
      custom_order_url: 'https://example.com/pedido',
      footer_brand: '© Loja',
      footer_document: 'CNPJ 00',
      footer_about_prefix: 'Sobre',
      footer_about_link_label: 'Site',
      footer_about_url: 'https://example.com',
      footer_about_suffix: '. Fim',
      footer_contact_prefix: 'Fale',
      footer_whatsapp_label: 'Zap',
      footer_whatsapp_url: 'https://wa.example/1',
      footer_contact_email_prefix: 'ou',
      footer_email: 'loja@example.com',
      social_instagram_url: 'https://instagram.example/a',
      social_facebook_url: 'https://facebook.example/a',
      social_whatsapp_url: 'https://wa.example/2',
    }
    const { container } = renderHome(content)

    expect(screen.getByText('Topo novo')).toBeInTheDocument()
    const title = screen.getByRole('heading', { level: 1 })
    expect(title).toHaveTextContent('Linha 1')
    expect(title).toHaveTextContent('Linha 2')
    expect(screen.getByText('Título do corte')).toBeInTheDocument()
    expect(screen.getByText('Desça')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Selecionados' }),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Nota nova').length).toBeGreaterThan(0)

    expect(
      screen.getByRole('heading', { name: 'Título CTA' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Texto CTA')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Botão CTA' }),
    ).toHaveAttribute('href', 'https://example.com/pedido')

    const socials = screen.getByRole('group', {
      name: 'Redes sociais da Amante da Picanha',
    })
    expect(
      within(socials).getAllByRole('link').map(link => link.getAttribute('href')),
    ).toEqual([
      'https://instagram.example/a',
      'https://facebook.example/a',
      'https://wa.example/2',
    ])

    const footer = container.querySelector('footer')
    expect(footer).toHaveTextContent('© Loja')
    expect(footer).toHaveTextContent('CNPJ 00')
    expect(footer).toHaveTextContent('. Fim')
    expect(
      within(footer).getByRole('link', { name: 'Site' }),
    ).toHaveAttribute('href', 'https://example.com')
    expect(
      within(footer).getByRole('link', { name: 'Zap' }),
    ).toHaveAttribute('href', 'https://wa.example/1')
    expect(
      within(footer).getByRole('link', { name: 'loja@example.com' }),
    ).toHaveAttribute('href', 'mailto:loja@example.com')
  })

  it('keeps the current texts as defaults when no content is provided', () => {
    renderHome(undefined)

    expect(
      screen.getByText('Amante da Picanha', { selector: '.eyebrow' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Acessórios personalizados',
    )
    expect(screen.getByText('O fio da lâmina.')).toBeInTheDocument()
    expect(screen.getByText('Role para explorar')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Destaques' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Encomendar faca personalizada' }),
    ).toBeInTheDocument()
    expect(screen.getByText('© Amante da Picanha')).toBeInTheDocument()
  })

  it('maps all editable home fields only for administrators', () => {
    const { container } = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
    })

    const fields = new Set([
      ...[...container.querySelectorAll('[data-home-edit-field]')]
        .map(node => node.getAttribute('data-home-edit-field')),
      ...[...container.querySelectorAll('[data-home-edit-related]')]
        .flatMap(node => node.getAttribute('data-home-edit-related').split(' ')),
    ])
    expect(fields).toEqual(new Set(HOME_CONTENT_KEYS))
  })

  it('keeps public home free of editing affordances', () => {
    const { container } = renderEditableHome(undefined, {
      canEdit: false,
      version: null,
    })

    expect(container.querySelector('[data-home-edit-field]')).toBeNull()
    expect(container.querySelector('.home-edit-bar')).toBeNull()
  })

  it('marks the collection note only when listings are present', () => {
    const { container } = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
    })
    expect(
      container.querySelectorAll('#destaques [data-home-edit-field="collection_note"]'),
    ).toHaveLength(1)
    expect(
      container.querySelectorAll('#facas [data-home-edit-field="collection_note"]'),
    ).toHaveLength(1)

    const demo = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
      products: [
        listingProduct({
          id: 10,
          slug: 'faca-demo',
          name: 'Faca Demo',
          featured: true,
          listing: false,
        }),
      ],
    })
    expect(
      demo.container.querySelector('[data-home-edit-field="collection_note"]'),
    ).toBeNull()
    expect(
      demo.container.querySelectorAll('[data-home-edit-field]').length,
    ).toBeGreaterThan(0)
    expect(
      screen.getAllByText('Catálogo demonstrativo · Preços ilustrativos').length,
    ).toBeGreaterThan(0)
  })

  it('edits only the clicked collection note occurrence with one field', async () => {
    const saveFields = vi.fn().mockResolvedValue({ kind: 'ok', status: 200 })
    const { user, container } = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
      saveFields,
    })

    const notes = [...container.querySelectorAll(
      '[data-home-edit-field="collection_note"]',
    )]
    expect(notes).toHaveLength(2)
    await user.dblClick(notes[1])
    const inputs = screen.getAllByLabelText('Nota de preços do catálogo')
    expect(inputs).toHaveLength(1)
    await user.clear(inputs[0])
    await user.type(inputs[0], 'Nota única')
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(saveFields).toHaveBeenCalledTimes(1)
    expect(saveFields).toHaveBeenCalledWith({ collection_note: 'Nota única' })
  })

  it('edits the CTA label and URL from the home link', async () => {
    const saveFields = vi.fn().mockResolvedValue({ kind: 'ok', status: 200 })
    const { user } = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
      saveFields,
    })

    await user.dblClick(
      screen.getByRole('link', { name: 'Encomendar faca personalizada' }),
    )
    const label = screen.getByLabelText('Texto do botão de encomenda')
    const url = screen.getByLabelText('Link do botão de encomenda (URL https)')
    await user.clear(label)
    await user.type(label, 'Peça agora')
    await user.clear(url)
    await user.type(url, 'https://example.com/pedido')
    await user.click(screen.getByRole('button', { name: 'Salvar' }))

    expect(saveFields).toHaveBeenCalledWith({
      custom_order_cta_label: 'Peça agora',
      custom_order_url: 'https://example.com/pedido',
    })
  })

  it('edits footer link pair, email and social icon fields', async () => {
    const { user } = renderEditableHome(undefined, {
      canEdit: true,
      version: 0,
    })

    await user.dblClick(
      screen.getByRole('link', { name: 'site oficial da Amante da Picanha' }),
    )
    expect(
      screen.getByLabelText('Rodapé — texto do link do site oficial'),
    ).toBeInTheDocument()
    expect(
      screen.getByLabelText('Rodapé — URL do site oficial (https)'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    await user.dblClick(
      screen.getByRole('link', { name: 'carlao.a_oliveira@hotmail.com' }),
    )
    expect(
      screen.getByLabelText('Rodapé — e-mail de contato'),
    ).toBeInTheDocument()
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    await user.dblClick(screen.getByAltText('Instagram'))
    expect(
      screen.getByLabelText('Instagram (URL https)'),
    ).toBeInTheDocument()
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
  })
})
