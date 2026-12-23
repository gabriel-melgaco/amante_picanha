import { useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { fetchPublicListing } from '../api/listings.js'
import { formatBRL, normalizeOptionText } from '../lib/cart.js'
import { useCart } from '../lib/CartContext.jsx'
import ListingShippingQuote from '../components/ListingShippingQuote.jsx'

const NOTICES = {
  paused: 'Este anúncio está pausado no momento. Não há compra online enquanto permanecer pausado.',
  ended: 'Este anúncio foi encerrado. Os dados abaixo são históricos e não há compra disponível.',
  unavailable: 'Este anúncio está indisponível no momento. Os dados abaixo são históricos e não há compra disponível.',
}

const ERRORS = {
  not_found: 'Anúncio não encontrado.',
  unavailable: 'O catálogo está indisponível no momento.',
  network: 'Não foi possível conectar ao catálogo.',
  invalid_response: 'Não foi possível ler a resposta do catálogo.',
}

function buildCanonicalListingOptions(options, choices, texts) {
  const canonical = []
  for (const option of options) {
    if (option.kind === 'single_choice') {
      const selectedChoiceId = choices[option.id]
      if (selectedChoiceId === undefined || selectedChoiceId === null) {
        if (option.required) {
          return { options: [], error: `Escolha uma opção para ${option.name}.` }
        }
        continue
      }
      const choice = (option.choices ?? []).find(
        item => item.id === selectedChoiceId,
      )
      if (!choice) {
        return { options: [], error: `Opção inválida em ${option.name}.` }
      }
      canonical.push({ optionId: option.id, choiceId: choice.id })
    } else if (option.kind === 'free_text') {
      const normalized = normalizeOptionText(texts[option.id] ?? '')
      if (normalized === null) {
        return { options: [], error: `Texto inválido em ${option.name}.` }
      }
      const maxLength = Number.isInteger(option.max_length) ? option.max_length : 500
      if (normalized.length > maxLength) {
        return {
          options: [],
          error: `Use no máximo ${maxLength} caracteres em ${option.name}.`,
        }
      }
      if (!normalized) {
        if (option.required) {
          return { options: [], error: `Preencha ${option.name}.` }
        }
        continue
      }
      canonical.push({ optionId: option.id, text: normalized })
    }
  }
  canonical.sort((a, b) => a.optionId - b.optionId)
  return { options: canonical, error: null }
}

export default function ListingDetail() {
  const { slug } = useParams()
  const location = useLocation()
  const [state, setState] = useState({
    status: 'loading',
    listing: null,
    error: null,
  })
  const [selected, setSelected] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [choices, setChoices] = useState({})
  const [texts, setTexts] = useState({})
  const [optionError, setOptionError] = useState(null)
  const [loadedMedia, setLoadedMedia] = useState(null)
  const [failedMedia, setFailedMedia] = useState(null)
  const [loadedThumbs, setLoadedThumbs] = useState({})
  const [failedThumbs, setFailedThumbs] = useState({})
  const [selectedMedia, setSelectedMedia] = useState(null)
  const { addListing, listingItems = [] } = useCart()
  const [addQuantity, setAddQuantity] = useState('1')

  useEffect(() => {
    const updateHeader = () => {
      document.body.classList.toggle(
        'listing-scrolled',
        window.scrollY > 24,
      )
    }
    updateHeader()
    window.addEventListener('scroll', updateHeader, { passive: true })
    return () => {
      window.removeEventListener('scroll', updateHeader)
      document.body.classList.remove('listing-scrolled')
    }
  }, [slug])

  useEffect(() => {
    const controller = new AbortController()
    setState(current => ({
      ...current,
      status: current.listing ? 'ready' : 'loading',
    }))
    fetchPublicListing(slug, { signal: controller.signal }).then(
      result => {
        if (controller.signal.aborted) return
        if (result.kind === 'ok') {
          setState({ status: 'ready', listing: result.listing, error: null })
          setSelectedMedia(null)
          setAddQuantity('1')
          setChoices({})
          setTexts({})
          setOptionError(null)
          setSelected(current => {
            if (
              result.listing.kind === 'kit'
              || !Array.isArray(result.listing.variants)
            ) {
              return null
            }
            if (result.listing.variants.some(item => item.id === current)) {
              return current
            }
            const preferred = result.listing.variants.find(item => item.available)
              ?? result.listing.variants[0]
            return preferred?.id ?? null
          })
          return
        }
        if (result.kind === 'aborted') return
        setState({ status: 'error', listing: null, error: result.kind })
      },
      () => {
        if (controller.signal.aborted) return
        setState({ status: 'error', listing: null, error: 'network' })
      },
    )
    return () => controller.abort()
  }, [slug, attempt])

  if (state.status === 'loading') {
    return (
      <section className="listing-page">
        <p className="catalog-status" role="status">Carregando anúncio…</p>
      </section>
    )
  }

  if (state.status === 'error') {
    return (
      <section className="listing-page">
        <p className="catalog-status" role="alert">
          {ERRORS[state.error] ?? ERRORS.invalid_response}{' '}
          <button type="button" onClick={() => setAttempt(value => value + 1)}>
            Tentar de novo
          </button>
        </p>
        <p>
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  }

  const listing = state.listing
  const isKit = listing.kind === 'kit'
  const category = isKit ? listing.category : listing.product?.category
  const variants = isKit ? [] : (listing.variants ?? [])
  const options = isKit ? [] : (listing.options ?? [])
  const fromCatalog = location.state?.catalogHit
  const backHit = fromCatalog?.slug
    ? { slug: fromCatalog.slug, productSlug: listing.slug }
    : category?.slug
      ? { slug: category.slug, productSlug: listing.slug }
      : null
  const backTo = backHit
    ? { pathname: '/', hash: `#${backHit.slug}` }
    : '/'
  const variant = isKit ? null : (
    variants.find(item => item.id === selected)
    ?? variants[0]
    ?? null
  )
  const title = isKit ? listing.title : listing.product.name
  const description = isKit ? listing.description : listing.product.description
  const blocked = Boolean(listing.notice)
  const deliveryUnavailable = !blocked && (
    isKit
      ? listing.unavailable_reason === 'shipping_profile_missing'
      : variant?.unavailable_reason === 'shipping_profile_missing'
  )
  const purchasable = !isKit && (
    !blocked
    && !deliveryUnavailable
    && Boolean(variant)
    && variant.available
    && !variant.sold_out
    && !listing.sold_out
  )
  const selectedQuantity = !isKit && variant
    ? listingItems
        .filter(item => (
          item.listingId === listing.id
          && item.kind === 'single'
          && item.variantId === variant.id
        ))
        .reduce((sum, item) => sum + item.quantity, 0)
    : 0
  const purchaseLimit = !isKit
    && variant?.purchase_limit !== null
    && variant?.purchase_limit !== undefined
    ? variant.purchase_limit
    : null
  const remainingQuantity = purchaseLimit === null
    ? null
    : Math.max(purchaseLimit - selectedQuantity, 0)
  const limitReached = remainingQuantity === 0
  const maxQuantity = remainingQuantity !== null && remainingQuantity > 0
    ? remainingQuantity
    : null
  const parsedQuantity = Number(addQuantity)
  const quantityToAdd = Number.isSafeInteger(parsedQuantity) && parsedQuantity >= 1
    ? (maxQuantity === null ? parsedQuantity : Math.min(parsedQuantity, maxQuantity))
    : 1
  const canAddKit = !blocked && !deliveryUnavailable
    && listing.available !== false
    && !listing.sold_out
    && listing.price_from !== null && listing.price_from !== undefined
  const canAddSingle = !blocked
    && !deliveryUnavailable
    && !listing.sold_out
    && Boolean(variant)
    && variant.available
    && !variant.sold_out
    && variant.effective_price !== null
    && variant.effective_price !== undefined
    && !limitReached
  const canAdd = isKit ? canAddKit : canAddSingle

  function buildCanonicalOptions() {
    if (isKit) return []
    const result = buildCanonicalListingOptions(options, choices, texts)
    if (result.error) {
      setOptionError(result.error)
      return null
    }
    return result.options
  }

  function buildQuoteItem() {
    const canonicalOptions = buildCanonicalOptions()
    if (canonicalOptions === null) return null
    setOptionError(null)
    if (isKit) {
      return { listing_id: listing.id, kind: 'kit', quantity: quantityToAdd }
    }
    if (!variant) return null
    return {
      listing_id: listing.id,
      kind: 'single',
      variant_id: variant.id,
      quantity: quantityToAdd,
      options: canonicalOptions.map(answer => (
        Object.hasOwn(answer, 'choiceId')
          ? { option_id: answer.optionId, choice_id: answer.choiceId }
          : { option_id: answer.optionId, text: answer.text }
      )),
    }
  }

  function handleAddToCart() {
    if (!canAdd) return
    const canonicalOptions = buildCanonicalOptions()
    if (canonicalOptions === null) return
    setOptionError(null)
    if (isKit) {
      addListing(
        { listingId: listing.id, kind: 'kit', options: [] },
        quantityToAdd,
      )
      return
    }
    addListing(
      {
        listingId: listing.id,
        kind: 'single',
        variantId: variant.id,
        options: canonicalOptions,
      },
      quantityToAdd,
    )
  }

  function handleQuantityChange(event) {
    const raw = event.target.value
    if (raw === '') {
      setAddQuantity('')
      return
    }
    const next = Number(raw)
    if (!Number.isSafeInteger(next) || next < 1) return
    setAddQuantity(String(maxQuantity === null ? next : Math.min(next, maxQuantity)))
  }

  function handleQuantityBlur() {
    setAddQuantity(String(quantityToAdd))
  }
  const listingImages = Array.isArray(listing.images)
    ? listing.images
    : (listing.image ? [listing.image] : [])
  const productImages = Array.isArray(listing.images)
    ? listing.images
    : (listing.product?.image ? [listing.product.image] : [])
  const galleryItems = []
  if (!isKit && variant?.image) galleryItems.push(variant.image)
  for (const item of (isKit ? listingImages : productImages)) {
    if (
      item
      && item.url
      && !galleryItems.some(existing => existing.url === item.url)
    ) {
      galleryItems.push(item)
    }
  }
  const selectedGalleryItem = selectedMedia
    ? galleryItems.find(item => item.url === selectedMedia)
    : null
  const media = selectedGalleryItem
    ?? (isKit ? (galleryItems[0] ?? listing.image) : (variant?.image ?? galleryItems[0] ?? listing.product?.image))
  const mediaLoaded = Boolean(media) && loadedMedia === media.url
  const mediaFailed = Boolean(media) && failedMedia === media.url
  const mediaIndex = Math.max(
    0,
    galleryItems.findIndex(item => item.url === media?.url),
  )

  function stepGallery(offset) {
    if (galleryItems.length < 2) return
    const next = (
      mediaIndex + offset + galleryItems.length
    ) % galleryItems.length
    setSelectedMedia(galleryItems[next].url)
  }

  const cartAction = (
    <div className="listing-cart-action">
      <div className="listing-cart-row">
        <label className="listing-cart-quantity">
          <span>Quantidade</span>
          <input
            type="number"
            min="1"
            step="1"
            max={maxQuantity ?? undefined}
            value={addQuantity === '' ? '' : String(quantityToAdd)}
            disabled={!canAdd}
            onChange={handleQuantityChange}
            onBlur={handleQuantityBlur}
          />
        </label>
        <button
          type="button"
          className="account-submit listing-cart-submit"
          disabled={!canAdd}
          aria-describedby={limitReached ? 'listing-cart-limit' : undefined}
          onClick={handleAddToCart}
        >
          <svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
            <path d="M2 4h3l2.4 11h11.3L21 7H6" />
            <circle cx="9" cy="19" r="1.2" />
            <circle cx="18" cy="19" r="1.2" />
          </svg>
          Adicionar ao carrinho
        </button>
      </div>
      {limitReached && (
        <p id="listing-cart-limit" className="field-hint">
          Limite de {variant.purchase_limit} unidade(s) no carrinho atingido.
        </p>
      )}
    </div>
  )

  const shippingItemKey = [
    listing.id,
    listing.kind,
    variant?.id ?? null,
    quantityToAdd,
    JSON.stringify(Object.entries(choices).sort(([left], [right]) => (
      Number(left) - Number(right)
    ))),
    JSON.stringify(Object.entries(texts).sort(([left], [right]) => (
      Number(left) - Number(right)
    ))),
  ].join('|')

  return (
    <section className="listing-page" aria-labelledby="listing-title">
      <p className="eyebrow">
        {category?.path || category?.name}
      </p>
      <div className="listing-heading">
        <Link
          className="listing-back"
          to={backTo}
          state={backHit ? { catalogHit: backHit } : undefined}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M10 6 5 11l5 5" />
            <path d="M5 11h8.5a5.5 5.5 0 0 1 5.5 5.5V19" />
          </svg>
          <span>Voltar</span>
        </Link>
        <h1 id="listing-title">{title}</h1>
      </div>

      {listing.notice && (
        <p className="listing-notice" role="status">{NOTICES[listing.notice]}</p>
      )}

      <div className={`listing-layout${galleryItems.length > 1 ? ' has-gallery' : ''}`}>
        <div className="listing-media">
          {media && !mediaFailed ? (
            <>
              {!mediaLoaded && (
                <span className="listing-media__loading" aria-hidden="true" />
              )}
              <img
                key={media.url}
                src={media.url}
                alt=""
                width={media.width}
                height={media.height}
                onLoad={() => setLoadedMedia(media.url)}
                onError={() => setFailedMedia(media.url)}
              />
            </>
          ) : 'Sem foto'}
          {galleryItems.length > 1 && (
            <>
              <button
                type="button"
                className="listing-media__arrow listing-media__arrow--prev"
                aria-label="Foto anterior"
                onClick={() => stepGallery(-1)}
              >
                <svg
                  aria-hidden="true"
                  focusable="false"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M15 18l-6-6 6-6" />
                </svg>
              </button>
              <button
                type="button"
                className="listing-media__arrow listing-media__arrow--next"
                aria-label="Próxima foto"
                onClick={() => stepGallery(1)}
              >
                <svg
                  aria-hidden="true"
                  focusable="false"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M9 6l6 6-6 6" />
                </svg>
              </button>
            </>
          )}
        </div>
        {galleryItems.length > 1 && (
          <div
            className="listing-gallery-thumbs"
            role="group"
            aria-label="Fotos do anúncio"
          >
            {galleryItems.map((item, index) => {
              const isSelected = item.url === media?.url
              return (
                <button
                  key={item.url}
                  type="button"
                  className={
                    `listing-gallery-thumb${isSelected ? ' is-selected' : ''}`
                  }
                  aria-label={`Ver foto ${index + 1}`}
                  aria-pressed={isSelected}
                  onClick={() => setSelectedMedia(item.url)}
                >
                  <img
                    src={item.url}
                    alt=""
                    width={item.width}
                    height={item.height}
                  />
                </button>
              )
            })}
          </div>
        )}
        <div className="listing-info">
          {!isKit && variants.length > 0 && (
            <fieldset className="listing-variants">
              <legend>Escolha a variante</legend>
              <div className="listing-variant-grid">
                {variants.map(item => {
                  const image = item.image ?? listing.product.image
                  const thumbLoaded = Boolean(image) && Boolean(loadedThumbs[image.url])
                  const thumbFailed = Boolean(image) && Boolean(failedThumbs[image.url])
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={
                        [
                          item.id === variant?.id && 'is-selected',
                          item.sold_out && 'is-sold-out',
                        ].filter(Boolean).join(' ') || undefined
                      }
                      aria-pressed={item.id === variant?.id}
                      onClick={() => {
                        setSelected(item.id)
                        setSelectedMedia(null)
                        setAddQuantity('1')
                      }}
                    >
                      <span className="listing-variant-main">
                        {image && !thumbFailed ? (
                          <img
                            className={
                              thumbLoaded
                                ? 'listing-variant-thumb'
                                : 'listing-variant-thumb is-loading'
                            }
                            src={image.url}
                            alt=""
                            width={image.width}
                            height={image.height}
                            onLoad={() => setLoadedThumbs(current => ({
                              ...current,
                              [image.url]: true,
                            }))}
                            onError={() => setFailedThumbs(current => ({
                              ...current,
                              [image.url]: true,
                            }))}
                          />
                        ) : (
                          <span
                            className="listing-variant-thumb listing-variant-thumb--empty"
                            aria-hidden="true"
                          />
                        )}
                        <span className="listing-variant-copy">
                          <strong>{item.label}</strong>
                          <span>
                            {item.effective_price
                              ? formatBRL(item.effective_price)
                              : 'Preço indisponível'}
                          </span>
                          {item.sold_out && <small>Esgotado</small>}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
            </fieldset>
          )}

          {!isKit && variant && (
            <div className="listing-price" aria-live="polite">
              <div className="listing-price-values">
                {variant.offer_price && variant.base_price && (
                  <span className="listing-base">
                    {formatBRL(variant.base_price)}
                  </span>
                )}
                <strong>
                  {variant.effective_price
                    ? formatBRL(variant.effective_price)
                    : 'Preço indisponível'}
                </strong>
                {variant.discount_percent && (
                  <span className="product-discount">
                    -{variant.discount_percent}%
                  </span>
                )}
              </div>
              <span className={
                blocked || deliveryUnavailable
                  ? 'listing-status listing-status--unavailable'
                  : purchasable
                    ? 'listing-status listing-status--available'
                    : 'listing-status listing-status--soldout'
              }>
                {blocked
                  ? 'Indisponível'
                  : deliveryUnavailable
                    ? 'Indisponível para entrega'
                    : purchasable
                      ? 'Disponível'
                      : 'Esgotado'}
              </span>
            </div>
          )}

          {!isKit && cartAction}

          {isKit && (
            <>
              <div className="listing-price" aria-live="polite">
                <div className="listing-price-values">
                  {listing.base_price_from && listing.discount_percent && (
                    <span className="listing-base">
                      {formatBRL(listing.base_price_from)}
                    </span>
                  )}
                  <strong>
                    {listing.price_from
                      ? formatBRL(listing.price_from)
                      : 'Preço indisponível'}
                  </strong>
                  {listing.discount_percent && (
                    <span className="product-discount">
                      -{listing.discount_percent}%
                    </span>
                  )}
                </div>
                <span className={
                  blocked || deliveryUnavailable
                    ? 'listing-status listing-status--unavailable'
                    : listing.sold_out
                      ? 'listing-status listing-status--soldout'
                      : 'listing-status listing-status--available'
                }>
                  {blocked
                    ? 'Indisponível'
                    : deliveryUnavailable
                      ? 'Indisponível para entrega'
                      : listing.sold_out
                        ? 'Esgotado'
                        : 'Disponível'}
                </span>
              </div>
              {cartAction}
              {listing.items.length > 0 && (
                <section
                  className="listing-kit-items"
                  aria-labelledby="kit-items-title"
                >
                  <h2 id="kit-items-title">Componentes do kit</h2>
                  <ul>
                    {listing.items.map((item, index) => (
                      <li key={`${item.product.id}-${item.variant.id}-${index}`}>
                        <strong>{item.quantity}× {item.product.name}</strong>
                        {item.variant.label && (
                          <span>{item.variant.label}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                  <p className="field-hint">
                    Quantidades fixas do kit. A disponibilidade depende do
                    estoque dos componentes e não constitui reserva.
                  </p>
                </section>
              )}
            </>
          )}

          {!isKit && variant?.purchase_limit !== null && variant?.purchase_limit !== undefined && (
            <p className="field-hint">
              Limite comercial de {variant.purchase_limit} unidade(s) por
              variante. O limite não garante reserva de estoque.
            </p>
          )}

          {!isKit && options.length > 0 && (
            <div className="listing-options">
              {options.map(option => (
                <fieldset key={option.id}>
                  <legend>
                    {option.name}
                    {option.required ? ' (obrigatória)' : ''}
                  </legend>
                  {option.kind === 'single_choice' ? (
                    <>
                      {(option.choices ?? []).map(choice => (
                        <label key={choice.id} className="field field--check">
                          <input
                            type="radio"
                            name={`listing-option-${option.id}`}
                            value={choice.id}
                            checked={choices[option.id] === choice.id}
                            onChange={() => {
                              setChoices(current => ({
                                ...current,
                                [option.id]: choice.id,
                              }))
                              setOptionError(null)
                            }}
                          />
                          {choice.label}
                        </label>
                      ))}
                      {!option.required
                        && choices[option.id] !== undefined
                        && choices[option.id] !== null && (
                          <button
                            type="button"
                            className="account-inline"
                            onClick={() => {
                              setChoices(current => {
                                const next = { ...current }
                                delete next[option.id]
                                return next
                              })
                              setOptionError(null)
                            }}
                          >
                            Limpar escolha
                          </button>
                        )}
                    </>
                  ) : (
                    <>
                      <input
                        type="text"
                        aria-label={option.name}
                        maxLength={option.max_length ?? 120}
                        value={texts[option.id] ?? ''}
                        aria-invalid={optionError ? true : undefined}
                        aria-describedby={optionError ? 'listing-option-error' : undefined}
                        onChange={event => {
                          setTexts(current => ({
                            ...current,
                            [option.id]: event.target.value,
                          }))
                          setOptionError(null)
                        }}
                      />
                      {Number.isInteger(option.max_length) && (
                        <small className="field-hint">
                          Máximo de {option.max_length} caracteres.
                        </small>
                      )}
                    </>
                  )}
                </fieldset>
              ))}
              {optionError && (
                <p id="listing-option-error" className="field-error" role="alert">
                  {optionError}
                </p>
              )}
              <p className="field-hint">
                As opções escolhidas são enviadas com o anúncio para a cotação
                do frete.
              </p>
            </div>
          )}

          {!blocked && !deliveryUnavailable && (
            <ListingShippingQuote
              buildQuoteItem={buildQuoteItem}
              itemKey={shippingItemKey}
              canCalculate={canAdd}
            />
          )}

          <p>
            <Link className="account-link" to="/">Voltar ao catálogo</Link>
          </p>
        </div>
      </div>

      {description && (
        <section
          className="listing-description-card"
          aria-labelledby="listing-description-title"
        >
          <h2 id="listing-description-title">Descrição</h2>
          <p className="listing-description">{description}</p>
        </section>
      )}
    </section>
  )
}
