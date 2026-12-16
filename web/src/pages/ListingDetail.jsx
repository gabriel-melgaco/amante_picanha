import { useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { fetchPublicListing } from '../api/listings.js'
import { formatBRL } from '../lib/cart.js'

const NOTICES = {
  paused: 'Este anúncio está pausado no momento. Os dados abaixo são históricos e não há compra disponível.',
  ended: 'Este anúncio foi encerrado. Os dados abaixo são históricos e não há compra disponível.',
  unavailable: 'Este anúncio está indisponível no momento. Os dados abaixo são históricos e não há compra disponível.',
}

const ERRORS = {
  not_found: 'Anúncio não encontrado.',
  unavailable: 'O catálogo está indisponível no momento.',
  network: 'Não foi possível conectar ao catálogo.',
  invalid_response: 'Não foi possível ler a resposta do catálogo.',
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
  const [loadedMedia, setLoadedMedia] = useState(null)
  const [failedMedia, setFailedMedia] = useState(null)
  const [loadedThumbs, setLoadedThumbs] = useState({})
  const [failedThumbs, setFailedThumbs] = useState({})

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
          setSelected(current => {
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
  const fromCatalog = location.state?.catalogHit
  const backHit = fromCatalog?.slug
    ? { slug: fromCatalog.slug, productSlug: listing.slug }
    : listing.product.category?.slug
      ? { slug: listing.product.category.slug, productSlug: listing.slug }
      : null
  const backTo = backHit
    ? { pathname: '/', hash: `#${backHit.slug}` }
    : '/'
  const variant = (
    listing.variants.find(item => item.id === selected)
    ?? listing.variants[0]
    ?? null
  )
  const blocked = Boolean(listing.notice)
  const purchasable = (
    !blocked
    && Boolean(variant)
    && variant.available
    && !variant.sold_out
    && !listing.sold_out
  )
  const media = variant?.image ?? listing.product.image
  const mediaLoaded = Boolean(media) && loadedMedia === media.url
  const mediaFailed = Boolean(media) && failedMedia === media.url

  return (
    <section className="listing-page" aria-labelledby="listing-title">
      <p className="eyebrow">
        {listing.product.category.path || listing.product.category.name}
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
        <h1 id="listing-title">{listing.product.name}</h1>
      </div>

      {listing.notice && (
        <p className="listing-notice" role="status">{NOTICES[listing.notice]}</p>
      )}

      <div className="listing-layout">
        <div className="listing-media" aria-hidden="true">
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
        </div>
        <div className="listing-info">
          {listing.variants.length > 0 && (
            <fieldset className="listing-variants">
              <legend>Escolha a variante</legend>
              <div className="listing-variant-grid">
                {listing.variants.map(item => {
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
                      onClick={() => setSelected(item.id)}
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

          {variant && (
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
                blocked
                  ? 'listing-status listing-status--unavailable'
                  : purchasable
                    ? 'listing-status listing-status--available'
                    : 'listing-status listing-status--soldout'
              }>
                {blocked ? 'Indisponível' : purchasable ? 'Disponível' : 'Esgotado'}
              </span>
            </div>
          )}

          {variant?.purchase_limit !== null && variant?.purchase_limit !== undefined && (
            <p className="field-hint">
              Limite comercial de {variant.purchase_limit} unidade(s) por
              variante. O limite não garante reserva de estoque.
            </p>
          )}

          {listing.options.length > 0 && (
            <div className="listing-options">
              {listing.options.map((option, index) => (
                <fieldset key={option.name}>
                  <legend>
                    {option.name}
                    {option.required ? ' (obrigatória)' : ''}
                  </legend>
                  {option.kind === 'single_choice' ? (
                    option.choices.map(choice => (
                      <label key={choice.label} className="field field--check">
                        <input
                          type="radio"
                          name={`listing-option-${index}`}
                          checked={choices[option.name] === choice.label}
                          onChange={() => setChoices(current => ({
                            ...current,
                            [option.name]: choice.label,
                          }))}
                        />
                        {choice.label}
                      </label>
                    ))
                  ) : (
                    <input
                      type="text"
                      aria-label={option.name}
                      maxLength={option.max_length ?? 120}
                      value={texts[option.name] ?? ''}
                      onChange={event => setTexts(current => ({
                        ...current,
                        [option.name]: event.target.value,
                      }))}
                    />
                  )}
                </fieldset>
              ))}
              <p className="field-hint">
                As opções são informativas nesta etapa e ainda não alteram o
                preço.
              </p>
            </div>
          )}

          <p className="listing-note">
            Compra online ainda não disponível para este anúncio.
          </p>
          <p>
            <Link className="account-link" to="/">Voltar ao catálogo</Link>
          </p>
        </div>
      </div>

      {listing.product.description && (
        <section
          className="listing-description-card"
          aria-labelledby="listing-description-title"
        >
          <h2 id="listing-description-title">Descrição</h2>
          <p className="listing-description">{listing.product.description}</p>
        </section>
      )}
    </section>
  )
}
