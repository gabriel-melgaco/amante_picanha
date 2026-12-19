import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import useClientPage from '../hooks/useClientPage.js'
import { fetchAddress, reviewCheckout } from '../api/clients.js'
import { useCart } from '../lib/CartContext.jsx'
import { cartLineUnavailableMessage, formatBRL, formatCents } from '../lib/cart.js'
import { CLIENTS_CHANGED_EVENT } from '../lib/clientEvents.js'
import {
  clearCheckoutIntent,
  markCheckoutIntent,
  checkoutState,
} from '../lib/checkoutIntent.js'
import AuthAlert from '../components/AuthAlert.jsx'
import ClientPageLayout from '../components/ClientPageLayout.jsx'
import {
  AddressBook,
  AddressLines,
} from './Addresses.jsx'
import {
  ConfirmProfile,
  EditProfile,
} from './CustomerData.jsx'

const TYPE_LABELS = {
  PF: 'Pessoa física (PF)',
  PJ: 'Pessoa jurídica (PJ)',
}

const STEPS = ['Carrinho', 'Identificação', 'Dados', 'Endereço', 'Revisão']

function Steps({ current, onNavigate }) {
  const currentIndex = STEPS.indexOf(current)
  return (
    <ol className="checkout-steps" aria-label="Etapas do checkout">
      {STEPS.map((step, index) => {
        const isCurrent = step === current
        const canGoBack = index < currentIndex
        return (
          <li key={step} aria-current={isCurrent ? 'step' : undefined}>
            {canGoBack ? (
              <button
                type="button"
                className="checkout-step-button"
                onClick={() => onNavigate(step)}
              >
                {step}
              </button>
            ) : (
              <span>{step}</span>
            )}
          </li>
        )
      })}
    </ol>
  )
}

function ProfileSummary({ profile, onEdit }) {
  const names = profile.person_type === 'PF'
    ? [['Nome', profile.full_name]]
    : [
        ['Razão social', profile.legal_name],
        ['Nome fantasia', profile.trade_name],
        ['Responsável', profile.responsible_name],
      ]
  return (
    <section className="account-section" aria-labelledby="checkout-profile-title">
      <div className="account-toolbar">
        <h2 id="checkout-profile-title">Dados do comprador</h2>
        <button className="account-secondary" type="button" onClick={onEdit}>
          Editar dados
        </button>
      </div>
      <div className="customer-identity">
        <p>
          <span className="identity-label">Tipo de pessoa</span>
          <strong>{TYPE_LABELS[profile.person_type]}</strong>
        </p>
        {names.map(([label, value]) => value ? (
          <p key={label}>
            <span className="identity-label">{label}</span>
            <strong>{value}</strong>
          </p>
        ) : null)}
        <p>
          <span className="identity-label">Documento</span>
          <strong>{profile.document_masked}</strong>
        </p>
        <p>
          <span className="identity-label">Telefone</span>
          <strong>{profile.phone}</strong>
        </p>
      </div>
    </section>
  )
}

function addressLabel(address) {
  return address.label || address.street
}

function RecentAddress({ address, onSelect }) {
  return (
    <section className="account-section" aria-labelledby="checkout-recent-title">
      <div className="account-toolbar">
        <h2 id="checkout-recent-title">Adicionado agora</h2>
        <button
          className="account-secondary"
          type="button"
          aria-label={`Selecionar endereço recém-adicionado ${addressLabel(address)}`}
          onClick={() => onSelect(address)}
        >
          Selecionar
        </button>
      </div>
      <div className="address-card">
        <h3>{address.label || 'Endereço'}</h3>
        <AddressLines address={address} />
      </div>
    </section>
  )
}

function ReviewedData({
  profile,
  address,
  items,
  listingLines,
  subtotalCents,
  onEditProfile,
  onEditAddress,
  onBackToCart,
}) {
  const names = profile.person_type === 'PF'
    ? [['Nome', profile.full_name]]
    : [
        ['Razão social', profile.legal_name],
        ['Nome fantasia', profile.trade_name],
        ['Responsável', profile.responsible_name],
      ]
  return (
    <section
      className="checkout-review-card"
      aria-labelledby="checkout-reviewed-title"
    >
      <h2 id="checkout-reviewed-title" tabIndex={-1}>Dados revisados</h2>
      <p className="account-pending">
        <strong>A compra ainda não foi realizada.</strong>{' '}
        Esta etapa apenas confere os dados; pedido, frete e pagamento não
        estão disponíveis.
      </p>

      <div className="customer-identity">
        <p>
          <span className="identity-label">Tipo de pessoa</span>
          <strong>{TYPE_LABELS[profile.person_type]}</strong>
        </p>
        {names.map(([label, value]) => value ? (
          <p key={label}>
            <span className="identity-label">{label}</span>
            <strong>{value}</strong>
          </p>
        ) : null)}
        <p>
          <span className="identity-label">Documento</span>
          <strong>{profile.document_masked}</strong>
        </p>
        <p>
          <span className="identity-label">Telefone</span>
          <strong>{profile.phone}</strong>
        </p>
      </div>

      <div className="checkout-review-address">
        <h3>Endereço escolhido</h3>
        <AddressLines address={address} />
      </div>

      <div className="checkout-review-items">
        <h3>Itens no carrinho</h3>
        <ul>
          {items.map(({ product, count }) => (
            <li key={`mock:${product.slug}`}>
              <span>{product.name} — {product.detail}</span>
              <span>{count} × {formatBRL(product.price)}</span>
            </li>
          ))}
          {listingLines
            .filter(line => line.status === 'ok')
            .map(line => (
              <li key={line.key}>
                <span>{line.name}{line.detail ? ` — ${line.detail}` : ''}</span>
                <span>{line.quantity} × {formatBRL(line.unitPrice)}</span>
              </li>
            ))}
        </ul>
        <p className="cart-total">
          <span>Subtotal ilustrativo</span>{' '}
          <strong>{formatCents(subtotalCents)}</strong>
        </p>
      </div>

      <div className="checkout-placeholder">
        <h3>Frete</h3>
        <p>Em breve: o cálculo do frete será feito pelo Melhor Envio.</p>
      </div>

      <div className="checkout-placeholder">
        <h3>Pagamento</h3>
        <p>Em breve: o pagamento será processado pelo Mercado Pago.</p>
      </div>

      <div className="checkout-finalize">
        <button
          className="account-submit"
          type="button"
          disabled
          aria-describedby="checkout-finalize-note"
        >
          Finalizar compra
        </button>
        <p id="checkout-finalize-note" className="account-pending">
          Frete e pagamento ainda não estão disponíveis. Nenhum pedido foi
          criado nem cobrado.
        </p>
      </div>

      <div className="account-actions">
        <button className="account-secondary" type="button" onClick={onEditProfile}>
          Editar dados
        </button>
        <button className="account-secondary" type="button" onClick={onEditAddress}>
          Editar endereço
        </button>
        <button className="account-secondary" type="button" onClick={onBackToCart}>
          Voltar ao carrinho
        </button>
      </div>
    </section>
  )
}

export function CheckoutRedirect() {
  const location = useLocation()
  return <Navigate to="/checkout" replace state={location.state} />
}

export default function Checkout({ catalogStatus, onRetryCatalog }) {
  const cart = useCart()
  const client = useClientPage()
  const reloadClient = client.reload
  const location = useLocation()
  const navigate = useNavigate()
  const [selected, setSelected] = useState(null)
  const [addressStep, setAddressStep] = useState(false)
  const [recentAddress, setRecentAddress] = useState(null)
  const [editingProfile, setEditingProfile] = useState(false)
  const [notice, setNotice] = useState(null)
  const [review, setReview] = useState({ phase: 'idle' })
  const [reviewMessage, setReviewMessage] = useState('')
  const [profileWriteUncertain, setProfileWriteUncertain] = useState(false)
  const [profileSync, setProfileSync] = useState({ phase: 'idle' })
  const [editingAddress, setEditingAddress] = useState(false)
  const [addressRevision, setAddressRevision] = useState(0)
  const [editRequest, setEditRequest] = useState(null)
  const ownerId = client.user?.id ?? null
  const ownerIdRef = useRef(ownerId)
  const previousOwner = useRef(ownerId)
  const wasReady = useRef(false)
  const mounted = useRef(true)
  const reviewEpoch = useRef(0)
  const reviewController = useRef(null)
  const profileSyncEpoch = useRef(0)
  const {
    listingItems = [],
    listingLines = [],
    listingStatus = 'idle',
    retryListingItems,
  } = cart
  const cartKey = [
    ...(cart.purchasable ?? []).map(({ slug, count }) => `${slug}:${count}`),
    ...(cart.listingItems ?? []).map(({ key, quantity }) => `${key}:${quantity}`),
  ].sort().join('|')
  const previousCartKey = useRef(cartKey)

  // Legacy items are kept in storage but never enter the review or an order.
  const entries = cart.purchasable ?? []
  const unavailableLines = listingLines.filter(line => line.status === 'unavailable')
  const cartReady = listingItems.length === 0
    || (listingStatus === 'ready' && unavailableLines.length === 0)
  const hasValidCart = entries.length > 0
    || (
      listingItems.length > 0
      && listingStatus === 'ready'
      && listingLines.every(line => line.status === 'ok')
    )

  const invalidateReview = useCallback((message = '') => {
    reviewEpoch.current += 1
    reviewController.current?.abort()
    reviewController.current = null
    setReview({ phase: 'idle' })
    setReviewMessage(message)
  }, [])

  const syncProfile = useCallback(async () => {
    const version = ++profileSyncEpoch.current
    const syncOwner = ownerIdRef.current
    const syncProfileId = client.profile?.id ?? null
    setProfileSync({ phase: 'checking' })
    const result = await reloadClient({ quiet: true })
    if (
      !mounted.current
      || version !== profileSyncEpoch.current
      || ownerIdRef.current !== syncOwner
    ) {
      return
    }
    if (result.kind === 'ok') {
      if (result.profile === null || result.profile.id !== syncProfileId) {
        setEditingAddress(false)
        setEditRequest(null)
        setProfileWriteUncertain(false)
      }
      setProfileSync({ phase: 'idle' })
      return
    }
    // A superseded read means another load now owns the profile state.
    setProfileSync({
      phase: result.kind === 'stale' || result.kind === 'aborted' ? 'idle' : 'error',
    })
  }, [reloadClient, client.profile?.id])

  useEffect(() => {
    mounted.current = true
    document.getElementById('account-title')?.focus()
    return () => {
      mounted.current = false
      reviewEpoch.current += 1
      reviewController.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (client.view === 'anonymous' || client.view === 'verification') {
      markCheckoutIntent()
    }
  }, [client.view])

  useEffect(() => {
    if (client.view === 'ready') clearCheckoutIntent()
  }, [client.view])

  useEffect(() => {
    ownerIdRef.current = ownerId
  }, [ownerId])

  useEffect(() => {
    if (previousOwner.current === ownerId) return
    previousOwner.current = ownerId
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    setSelected(null)
    setAddressStep(false)
    setRecentAddress(null)
    setEditingProfile(false)
    setNotice(null)
    setProfileWriteUncertain(false)
    setEditingAddress(false)
    setEditRequest(null)
    invalidateReview('')
  }, [ownerId, invalidateReview])

  useEffect(() => {
    if (client.view === 'ready') {
      wasReady.current = true
      return
    }
    if (!wasReady.current) return
    // The page left its confirmed state (logout, account change, revoked
    // access or a failed reload): private state must not survive it.
    wasReady.current = false
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    setSelected(null)
    setAddressStep(false)
    setRecentAddress(null)
    setEditingProfile(false)
    setNotice(null)
    setProfileWriteUncertain(false)
    setEditingAddress(false)
    setEditRequest(null)
    invalidateReview('')
  }, [client.view, invalidateReview])

  useEffect(() => {
    if (previousCartKey.current === cartKey) return
    previousCartKey.current = cartKey
    if (review.phase === 'ready' || review.phase === 'loading') {
      invalidateReview('Os itens do carrinho mudaram. Revise os dados novamente.')
    }
  }, [cartKey, review.phase, invalidateReview])

  useEffect(() => {
    function handleExternalChange(event) {
      const detail = event.detail ?? {}
      if (detail.kind === 'profile') {
        setProfileWriteUncertain(detail.uncertain === true)
        invalidateReview('Os dados do comprador mudaram. Revise os dados novamente.')
        syncProfile()
        return
      }
      if (detail.kind !== 'address') return

      setAddressRevision(current => current + 1)
      invalidateReview('Os endereços da conta mudaram. Revise os dados novamente.')
      if (detail.id !== selected?.address.id) return
      if (detail.uncertain === true) {
        setSelected(null)
        setEditRequest(null)
        return
      }
      const fetchOwner = ownerId
      fetchAddress(detail.id).then(result => {
        if (!mounted.current || ownerIdRef.current !== fetchOwner) return
        if (result.kind === 'ok') {
          setSelected(current => (
            current?.address.id === detail.id
              ? { ownerId: fetchOwner, address: result.address }
              : current
          ))
        } else if (result.kind === 'not_found') {
          setSelected(current => (
            current?.address.id === detail.id ? null : current
          ))
        }
      })
    }

    window.addEventListener(CLIENTS_CHANGED_EVENT, handleExternalChange)
    return () => window.removeEventListener(CLIENTS_CHANGED_EVENT, handleExternalChange)
  }, [selected?.address.id, ownerId, syncProfile, invalidateReview])

  useEffect(() => {
    if (review.phase !== 'ready') return
    document.getElementById('checkout-reviewed-title')?.focus()
  }, [review.phase])

  function handleProfileSaved(profile, message, tone = 'success') {
    const hadReview = review.phase === 'ready' || review.phase === 'loading'
    profileSyncEpoch.current += 1
    setProfileSync({ phase: 'idle' })
    client.setProfile(profile)
    setEditingProfile(false)
    setEditRequest(null)
    setNotice(message ? { message, tone } : null)
    invalidateReview(
      hadReview
        ? 'Os dados do comprador mudaram. Revise os dados novamente.'
        : '',
    )
    if (tone !== 'error') setProfileWriteUncertain(false)
  }

  function handleProfileWriteUncertain() {
    setProfileWriteUncertain(true)
    invalidateReview('A alteração do cadastro está pendente de verificação. Aguarde para revisar novamente.')
  }

  function handleNotice(message, tone = 'success') {
    setNotice(message ? { message, tone } : null)
  }

  function handleAddressSaved(address, editedId) {
    setEditRequest(null)
    if (editedId === null) {
      setRecentAddress(address)
      return
    }
    if (selected?.address.id === editedId) {
      setSelected({ ownerId, address })
      invalidateReview('O endereço escolhido foi alterado. Revise os dados novamente.')
    }
  }

  function handleAddressWritingChange(active) {
    setEditingAddress(active)
    if (active) {
      invalidateReview('Conclua a edição do endereço antes de revisar os dados.')
    } else {
      setReviewMessage('')
    }
  }

  function handleAddressWriteUncertain(operation) {
    setEditRequest(null)
    const selectedEdit = (
      operation.kind === 'edit'
      && operation.addressID === selected?.address.id
    )
    if (selectedEdit) {
      setSelected(null)
      invalidateReview('A edição do endereço está pendente de verificação. Selecione-o novamente depois.')
      return
    }
    invalidateReview('A gravação de um endereço está pendente de verificação. Aguarde antes de revisar.')
  }

  function selectAddress(address) {
    if (!ownerId) return
    setSelected({ ownerId, address })
    setAddressStep(false)
    setRecentAddress(null)
    setEditRequest(null)
    invalidateReview('')
  }

  async function requestReview() {
    if (
      !selected
      || selected.ownerId !== ownerId
      || profileWriteUncertain
      || profileSync.phase !== 'idle'
      || editingProfile
      || editingAddress
      || !cartReady
      || review.phase === 'loading'
    ) {
      return
    }
    const addressId = selected.address.id
    const version = ++reviewEpoch.current
    reviewController.current?.abort()
    const controller = new AbortController()
    reviewController.current = controller
    setAddressStep(false)
    setEditRequest(null)
    setReview({ phase: 'loading' })
    setReviewMessage('')

    let result
    try {
      result = await reviewCheckout(addressId, { signal: controller.signal })
    } catch {
      result = { kind: 'invalid_response', status: 0 }
    }
    if (!mounted.current || version !== reviewEpoch.current) return
    reviewController.current = null

    if (result.kind === 'ok') {
      if (result.address.id !== addressId || selected.ownerId !== ownerId) {
        invalidateReview('A seleção mudou. Revise os dados novamente.')
        return
      }
      setReview({
        phase: 'ready',
        profile: result.profile,
        address: result.address,
      })
      return
    }
    if (result.kind === 'aborted') return

    if (result.kind === 'not_found') {
      setSelected(null)
      setAddressRevision(current => current + 1)
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('O endereço escolhido não foi encontrado. Selecione outro endereço.')
      return
    }
    if (result.kind === 'profile_required') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Confirme o cadastro comercial antes de revisar os dados.')
      await client.reload()
      return
    }
    if (result.kind === 'profile_incomplete') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Complete os dados do comprador para revisar os dados.')
      return
    }
    if (result.kind === 'address_incomplete') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Complete o endereço escolhido para revisar os dados.')
      return
    }
    if (['anonymous', 'verification_required', 'inactive', 'forbidden'].includes(result.kind)) {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Sua sessão mudou. Entre novamente para revisar os dados.')
      await client.reload()
      return
    }
    if (result.kind === 'csrf') {
      setReview({ phase: 'error', kind: result.kind })
      setReviewMessage('Sua sessão de segurança expirou. Tente revisar novamente.')
      return
    }
    setReview({ phase: 'error', kind: result.kind })
    if (['disabled', 'timeout', 'network', 'server', 'invalid_response', 'http'].includes(result.kind)) {
      setReviewMessage('Não foi possível revisar os dados agora. Seu carrinho e a seleção foram mantidos.')
      return
    }
    setReviewMessage('Não foi possível revisar os dados. Tente novamente.')
  }

  function editProfileFromReview() {
    invalidateReview('Revise os dados depois da edição.')
    setEditRequest(null)
    setAddressStep(false)
    setEditingProfile(true)
  }

  function editAddressFromReview() {
    if (review.phase !== 'ready') return
    const id = review.address.id
    invalidateReview('Revise os dados depois da edição do endereço.')
    setAddressStep(true)
    setEditRequest({ id, nonce: Date.now() })
  }

  function backToCart() {
    document.getElementById('cart')?.showModal()
  }

  function goToStep(step) {
    if (step === 'Carrinho') {
      backToCart()
      return
    }
    if (step === 'Identificação') {
      navigate('/account')
      return
    }
    if (client.view !== 'ready' || !client.profile) return
    if (step === 'Dados') {
      editProfileFromReview()
      return
    }
    if (step === 'Endereço') {
      invalidateReview('')
      setEditingProfile(false)
      setAddressStep(true)
    }
  }

  const reviewItems = entries.map(({ product, count }) => ({
    product,
    count,
  }))

  let body
  let view = client.view

  if (catalogStatus === 'loading') {
    view = 'ready'
    body = <p className="account-pending" role="status">Carregando o catálogo…</p>
  } else if (catalogStatus === 'error') {
    view = 'ready'
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          Não foi possível carregar o catálogo.
        </AuthAlert>
        <p className="account-pending">
          Seus itens continuam no carrinho. Tente carregar os detalhes novamente.
        </p>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={onRetryCatalog}>
            Tentar de novo
          </button>
        </div>
      </>
    )
  } else if (cart.blocked) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-legacy-title">
        <h2 id="checkout-legacy-title">
          Há itens antigos no carrinho
        </h2>
        <AuthAlert tone="error" autoFocus>
          Itens de um catálogo anterior não podem ser enviados ao checkout por
          preço de anúncio, mesmo quando o identificador coincide com um anúncio
          atual. Remova-os no carrinho para continuar; eles não são migrados
          automaticamente.
        </AuthAlert>
        <p>
          <button
            className="account-secondary"
            type="button"
            onClick={backToCart}
          >
            Abrir carrinho
          </button>
          {' '}
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (listingItems.length > 0 && listingStatus === 'loading') {
    view = 'ready'
    body = (
      <p className="account-pending" role="status">Carregando itens do carrinho…</p>
    )
  } else if (listingStatus === 'error') {
    view = 'ready'
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          Não foi possível carregar os itens do carrinho.
        </AuthAlert>
        <p className="account-pending">
          Seus itens continuam no carrinho. Tente carregar os detalhes novamente.
        </p>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={retryListingItems}>
            Tentar de novo
          </button>
        </div>
      </>
    )
  } else if (entries.length === 0 && listingItems.length === 0) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-empty-title">
        <h2 id="checkout-empty-title">Seu carrinho está vazio.</h2>
        <p className="account-pending">
          Adicione uma faca ou outro item ao carrinho para continuar.
        </p>
        <p>
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (unavailableLines.length > 0) {
    view = 'ready'
    body = (
      <section className="account-section" aria-labelledby="checkout-unavailable-title">
        <h2 id="checkout-unavailable-title">Itens indisponíveis no carrinho</h2>
        <AuthAlert tone="error" autoFocus>
          Alguns itens não podem ser comprados agora. Ajuste o carrinho para continuar.
        </AuthAlert>
        <ul className="checkout-unavailable-list">
          {unavailableLines.map(line => (
            <li key={line.key}>
              <strong>{line.name}</strong> — {cartLineUnavailableMessage(line)}
            </li>
          ))}
        </ul>
        <p>
          <button className="account-secondary" type="button" onClick={backToCart}>
            Abrir carrinho
          </button>
          {' '}
          <Link className="account-link" to="/">Voltar ao catálogo</Link>
        </p>
      </section>
    )
  } else if (client.view === 'ready') {
    body = (
      <>
        {notice && <AuthAlert tone={notice.tone ?? 'success'} autoFocus>{notice.message}</AuthAlert>}
        {client.profile === null ? (
          <ConfirmProfile
            key={client.user?.id}
            user={client.user}
            onConfirmed={handleProfileSaved}
            onNotice={message => handleNotice(message)}
            onReload={client.reload}
          />
        ) : review.phase === 'ready' ? (
          <ReviewedData
            profile={review.profile}
            address={review.address}
            items={reviewItems}
            listingLines={listingLines}
            subtotalCents={cart.subtotalCents}
            onEditProfile={editProfileFromReview}
            onEditAddress={editAddressFromReview}
            onBackToCart={backToCart}
          />
        ) : (
          <>
            {profileSync.phase === 'checking' && (
              <p className="account-pending" role="status">Atualizando os dados do comprador…</p>
            )}
            {profileSync.phase === 'error' && (
              <AuthAlert tone="error">
                Não foi possível atualizar os dados do comprador; a revisão está bloqueada até a leitura ser concluída. Os dados abaixo são da última leitura confirmada; o endereço em edição foi mantido.{' '}
                <button className="account-inline" type="button" onClick={syncProfile}>
                  Tentar atualizar novamente
                </button>
              </AuthAlert>
            )}
            {profileWriteUncertain && (
              <AuthAlert tone="error" autoFocus>
                A alteração do cadastro não foi confirmada e pode ainda ser aplicada.
                {!editingProfile && (
                  <>
                    {' '}
                    <button
                      className="account-inline"
                      type="button"
                      onClick={() => setEditingProfile(true)}
                    >
                      Revisar e salvar os dados novamente
                    </button>
                  </>
                )}
              </AuthAlert>
            )}
            {editingProfile ? (
              <section className="account-section" aria-labelledby="checkout-edit-title">
                <div className="account-toolbar">
                  <h2 id="checkout-edit-title">Editar dados</h2>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setEditingProfile(false)}
                    disabled={profileWriteUncertain}
                  >
                    Cancelar edição
                  </button>
                </div>
                <EditProfile
                  key={`${client.user?.id}-${client.profile.id}-${client.profile.updated_at}`}
                  profile={client.profile}
                  onSaved={handleProfileSaved}
                  onReload={client.reload}
                  onWriteUncertain={handleProfileWriteUncertain}
                  notifyChanges={false}
                />
              </section>
            ) : (
              <ProfileSummary
                profile={client.profile}
                onEdit={() => {
                  invalidateReview('Revise os dados depois da edição.')
                  setEditingProfile(true)
                }}
              />
            )}

            <AddressBook
              key={`${client.user?.id}-${client.profile.id}`}
              profile={client.profile}
              title="Endereço"
              onNotice={message => handleNotice(message)}
              onReload={client.reload}
              selectable
              selectedId={selected?.address.id ?? null}
              onSelect={selectAddress}
              onAddressSaved={handleAddressSaved}
              onWriteUncertain={handleAddressWriteUncertain}
              onEditingChange={handleAddressWritingChange}
              editRequest={editRequest}
              revision={addressRevision}
              notifyChanges={false}
              showReadiness={false}
            />

            {selected && (
              <p className="checkout-selected" role="status">
                Endereço selecionado: {addressLabel(selected.address)}. A revisão será feita abaixo.
              </p>
            )}

            {recentAddress && (
              <RecentAddress address={recentAddress} onSelect={selectAddress} />
            )}

            <section className="account-section" aria-labelledby="checkout-review-title">
              <h2 id="checkout-review-title">Revisão</h2>
              <p className="account-pending">
                Confira os dados do comprador e o endereço escolhido antes de continuar.
              </p>
              {profileSync.phase !== 'idle' && (
                <p className="account-pending">
                  {profileSync.phase === 'checking'
                    ? 'Aguarde a atualização dos dados do comprador.'
                    : 'Atualize os dados do comprador antes de revisar.'}
                </p>
              )}
              {review.phase === 'error' && reviewMessage && (
                <AuthAlert tone="error" autoFocus>{reviewMessage}</AuthAlert>
              )}
              {review.phase !== 'error' && reviewMessage && (
                <p className="account-pending" role="status">{reviewMessage}</p>
              )}
              {review.phase === 'loading' && (
                <p className="account-pending" role="status">Revisando dados…</p>
              )}
              <div className="account-actions">
                <button
                  className="account-submit"
                  type="button"
                  onClick={requestReview}
                  disabled={
                    !selected
                    || review.phase === 'loading'
                    || profileWriteUncertain
                    || profileSync.phase !== 'idle'
                    || editingProfile
                    || editingAddress
                    || !cartReady
                  }
                >
                  {review.phase === 'loading'
                    ? 'Revisando…'
                    : review.phase === 'error'
                      ? 'Tentar revisar novamente'
                      : 'Revisar dados'}
                </button>
              </div>
            </section>
          </>
        )}
      </>
    )
  }

  let current = 'Carrinho'
  if (catalogStatus === 'success' && hasValidCart && !cart.blocked) {
    current = 'Identificação'
    if (client.view === 'ready') {
      if (client.profile === null || editingProfile) current = 'Dados'
      else if (!selected || addressStep) current = 'Endereço'
      else current = 'Revisão'
    }
  }

  return (
    <ClientPageLayout
      title="Checkout"
      intro="Confira os dados e os itens antes de finalizar. Frete e pagamento estarão disponíveis em breve."
      view={view}
      error={client.error}
      onRetry={client.retry}
      before={<Steps current={current} onNavigate={goToStep} />}
      authState={checkoutState(location)}
      onAuthIntent={markCheckoutIntent}
    >
      {body}
    </ClientPageLayout>
  )
}
