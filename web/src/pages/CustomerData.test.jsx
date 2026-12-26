import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerData, { EditProfile } from './CustomerData.jsx'
import { CLIENTS_CHANGED_EVENT } from '../lib/clientEvents.js'

let auth

vi.mock('../auth/useAuth.js', () => ({
  useAuth: () => auth,
}))

vi.mock('../api/clients.js', () => ({
  confirmClientProfile: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  updateClientProfile: vi.fn(),
}))

import {
  confirmClientProfile,
  fetchClientProfile,
  fetchReadiness,
  updateClientProfile,
} from '../api/clients.js'

const PROFILE = {
  id: 7,
  person_type: 'PF',
  document_masked: '***.***.***-25',
  identity_locked: true,
  full_name: 'Ana Exemplo',
  phone: '11912345678',
  created_at: '2026-12-11T12:00:00+00:00',
  updated_at: '2026-12-11T12:00:00+00:00',
}

function renderCustomer(props = {}) {
  return render(
    <MemoryRouter initialEntries={['/account/customer']}>
      <Routes>
        <Route path="/account/customer" element={<CustomerData {...props} />} />
        <Route path="/account" element={<p>Minha conta</p>} />
        <Route path="/account/login" element={<p>Tela de entrar</p>} />
        <Route path="/account/verify-email" element={<p>Tela de confirmação</p>} />
        <Route path="/" element={<p>Catálogo</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

async function fillPfForm(user) {
  await user.type(screen.getByLabelText('Nome completo'), 'Ana Exemplo')
  await user.type(screen.getByLabelText('CPF'), '529.982.247-25')
  await user.type(screen.getByLabelText('Telefone com DDD'), '(11) 91234-5678')
}

async function openReview(user) {
  await user.click(screen.getByRole('button', { name: 'Revisar cadastro' }))
  return screen.getByRole('dialog', { name: 'Confira seu cadastro' })
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: {
      id: 1,
      email: 'ana@example.invalid',
      display_name: 'Ana Exemplo',
    },
    capabilities: {},
    verificationRequired: false,
    refresh: vi.fn().mockResolvedValue({ status: 'authenticated' }),
  }
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
  fetchReadiness.mockResolvedValue({
    kind: 'ok',
    status: 200,
    ready: true,
    missing: [],
  })
  confirmClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
  updateClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
})

describe('CustomerData access states', () => {
  it('offers login without loading commercial data when the session is absent', () => {
    auth.status = 'anonymous'
    renderCustomer()

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(fetchClientProfile).not.toHaveBeenCalled()
  })

  it('follows the existing email verification flow', () => {
    auth.status = 'anonymous'
    auth.verificationRequired = true
    renderCustomer()

    expect(screen.getByRole('link', { name: 'Ver instruções de confirmação' }))
      .toHaveAttribute('href', '/account/verify-email')
    expect(fetchClientProfile).not.toHaveBeenCalled()
  })

  it('retries an unavailable authentication service without treating it as no profile', async () => {
    auth.status = 'unavailable'
    renderCustomer()

    expect(screen.getByRole('alert')).toHaveTextContent(/autenticação está indisponível/i)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(auth.refresh).toHaveBeenCalledTimes(1)
  })

  it('aligns AuthContext when a clients read reports an expired session', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'anonymous', status: 401 })
    renderCustomer()

    expect(await screen.findByRole('link', { name: 'Entrar' })).toBeInTheDocument()
    await waitFor(() => {
      expect(auth.refresh).toHaveBeenCalledWith({ quiet: true })
    })
  })

  it('shows a CSRF security state distinctly and offers an explicit retry', async () => {
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'csrf', status: 403 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()

    expect(await screen.findByText(/sessão de segurança expirou/i)).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByText(/Confirme seu cadastro comercial/i)).toBeInTheDocument()
  })

  it('maps a clients 403 verification state and an inactive account without treating them as CSRF', async () => {
    fetchClientProfile.mockResolvedValueOnce({ kind: 'verification_required', status: 403 })
    const verification = renderCustomer()
    expect(await screen.findByRole('link', { name: 'Ver instruções de confirmação' }))
      .toHaveAttribute('href', '/account/verify-email')
    expect(auth.refresh).toHaveBeenCalledWith({ quiet: true })
    verification.unmount()

    fetchClientProfile.mockResolvedValueOnce({ kind: 'inactive', status: 403 })
    renderCustomer()
    expect(await screen.findByRole('alert')).toHaveTextContent(/conta está inativa/i)
  })

  it('shows the disabled service distinctly and retries the commercial read', async () => {
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'disabled', status: 503 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()

    expect(await screen.findByRole('alert')).toHaveTextContent(/serviço de cadastro está indisponível/i)
    expect(screen.queryByText(/Confirme seu cadastro comercial/i)).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Tentar de novo' }))
    expect(await screen.findByText(/Confirme seu cadastro comercial/i)).toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(2)
  })
})

describe('CustomerData confirmation', () => {
  it('shows the PF/PJ choice and manual fields without requiring checkout', async () => {
    const user = userEvent.setup()
    renderCustomer()

    expect(await screen.findByText(/Confirme seu cadastro comercial/i)).toBeInTheDocument()
    expect(screen.getByText(/necessários para prosseguir ao futuro checkout/i)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Pessoa física/ })).toBeChecked()
    expect(screen.getByLabelText('Nome completo')).toBeInTheDocument()
    expect(screen.getByLabelText('CPF')).toHaveAttribute('inputmode', 'text')

    await user.click(screen.getByRole('radio', { name: /Pessoa jurídica/ }))

    expect(screen.queryByLabelText('Nome completo')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Razão social')).toBeInTheDocument()
    expect(screen.getByLabelText('CNPJ')).toBeInTheDocument()
    expect(screen.getByLabelText('Nome do responsável')).toBeInTheDocument()
    expect(screen.getByLabelText('Nome fantasia (opcional)')).toBeInTheDocument()
  })

  it('opens the review dialog without writing, and back does not write', async () => {
    const user = userEvent.setup()
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)

    const dialog = await openReview(user)

    expect(confirmClientProfile).not.toHaveBeenCalled()
    expect(within(dialog).getByText(/Após confirmar, você não poderá alterar o tipo de pessoa nem o CPF\/CNPJ/i)).toBeInTheDocument()
    expect(within(dialog).getByText('52998224725')).toBeInTheDocument()
    expect(within(dialog).getByText('Ana Exemplo')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Voltar e corrigir' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(confirmClientProfile).not.toHaveBeenCalled()
    expect(screen.getByLabelText('CPF')).toHaveValue('529.982.247-25')
    expect(screen.getByRole('button', { name: 'Revisar cadastro' })).toHaveFocus()
  })

  it('keeps a document conflict next to the document field', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({ kind: 'document_unavailable', status: 409 })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText('Este documento já está vinculado a outra conta.')).toBeInTheDocument()
    expect(screen.getByLabelText('CPF')).toHaveFocus()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('submits exactly the reviewed snapshot and reads back the masked profile', async () => {
    const user = userEvent.setup()
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)

    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    await waitFor(() => expect(confirmClientProfile).toHaveBeenCalledTimes(1))
    expect(confirmClientProfile).toHaveBeenCalledWith(
      {
        person_type: 'PF',
        document: '52998224725',
        full_name: 'Ana Exemplo',
        phone: '11912345678',
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(await screen.findByText('***.***.***-25')).toBeInTheDocument()
    expect(screen.getByText(/documento não podem ser alterados pelo cliente/i)).toBeInTheDocument()
    expect(screen.queryByLabelText('CPF')).not.toBeInTheDocument()
    expect(document.body.textContent).not.toContain('52998224725')
  })

  it('guards against a double confirmation click', async () => {
    const user = userEvent.setup()
    let resolve
    confirmClientProfile.mockReturnValue(new Promise(done => { resolve = done }))
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    const confirm = within(dialog).getByRole('button', { name: 'Confirmar e salvar' })

    fireEvent.click(confirm)
    fireEvent.click(confirm)

    expect(confirmClientProfile).toHaveBeenCalledTimes(1)
    resolve({ kind: 'ok', status: 200, profile: PROFILE })
    expect(await screen.findByText('***.***.***-25')).toBeInTheDocument()
  })

  it('preserves an alphanumeric CNPJ and the responsible name for PJ', async () => {
    const user = userEvent.setup()
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await user.click(screen.getByRole('radio', { name: /Pessoa jurídica/ }))
    await user.type(screen.getByLabelText('Razão social'), 'Picanha Exemplo Ltda')
    await user.type(screen.getByLabelText('Nome fantasia (opcional)'), 'Amante Exemplo')
    await user.type(screen.getByLabelText('Nome do responsável'), 'Ana Exemplo')
    await user.type(screen.getByLabelText('CNPJ'), '12.abc.345/01de-35')
    await user.type(screen.getByLabelText('Telefone com DDD'), '11912345678')

    const dialog = await openReview(user)
    expect(within(dialog).getByText('12ABC34501DE35')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    await waitFor(() => expect(confirmClientProfile).toHaveBeenCalledWith(
      {
        person_type: 'PJ',
        document: '12ABC34501DE35',
        legal_name: 'Picanha Exemplo Ltda',
        trade_name: 'Amante Exemplo',
        responsible_name: 'Ana Exemplo',
        phone: '11912345678',
      },
      expect.any(Object),
    ))
  })

  it('renders known server field errors and a general safe message', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({
      kind: 'validation',
      status: 400,
      code: 'validation_error',
      detail: 'Dados inválidos.',
      fields: {
        document: ['Documento inválido.'],
        non_field_errors: ['Campo desconhecido.'],
      },
    })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText('Documento inválido.')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Campo desconhecido.')
    expect(screen.getByLabelText('CPF')).toHaveFocus()
  })

  it('shows a person-type server error on the fieldset and focuses the choice', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({
      kind: 'validation',
      status: 400,
      fields: { person_type: ['Tipo de pessoa inválido.'] },
    })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText('Tipo de pessoa inválido.')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Pessoa física/ })).toHaveFocus()
  })

  it('recovers a confirmation with a lost response by reading the persisted state', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText('***.***.***-25')).toBeInTheDocument()
    expect(screen.getByText(/já possui um cadastro para esta conta/i)).toBeInTheDocument()
    expect(confirmClientProfile).toHaveBeenCalledTimes(1)
    expect(fetchClientProfile).toHaveBeenCalledTimes(2)
  })

  it('offers only explicit, safe recovery when no profile was found after a lost response', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({ kind: 'timeout', status: 0 })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText(/Não encontramos um cadastro confirmado/i)).toBeInTheDocument()
    expect(confirmClientProfile).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Tentar confirmar novamente' }))

    await waitFor(() => expect(confirmClientProfile).toHaveBeenCalledTimes(2))
    expect(confirmClientProfile).toHaveBeenLastCalledWith(
      {
        person_type: 'PF',
        document: '52998224725',
        full_name: 'Ana Exemplo',
        phone: '11912345678',
      },
      expect.any(Object),
    )
  })

  it('does not allow a new confirmation until the readback succeeds', async () => {
    const user = userEvent.setup()
    confirmClientProfile.mockResolvedValue({ kind: 'network', status: 0 })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText(/Não foi possível verificar o estado do cadastro/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar confirmar novamente' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Voltar ao formulário' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))
    expect(await screen.findByRole('button', { name: 'Tentar confirmar novamente' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Voltar ao formulário' }))
    expect(screen.getByLabelText('CPF')).toHaveValue('529.982.247-25')
    expect(confirmClientProfile).toHaveBeenCalledTimes(1)
  })

  it('surfaces a retry document conflict in the form instead of the pending panel', async () => {
    const user = userEvent.setup()
    confirmClientProfile
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({ kind: 'document_unavailable', status: 409 })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText(/Não encontramos um cadastro confirmado/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar confirmar novamente' }))

    expect(await screen.findByText('Este documento já está vinculado a outra conta.')).toBeInTheDocument()
    expect(screen.queryByText('Confirmação pendente')).not.toBeInTheDocument()
    expect(screen.getByLabelText('CPF')).toHaveFocus()
  })

  it('surfaces a retry validation error with its known field and general message', async () => {
    const user = userEvent.setup()
    confirmClientProfile
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({
        kind: 'validation',
        status: 400,
        fields: {
          document: ['Documento inválido.'],
          non_field_errors: ['Campo desconhecido.'],
        },
      })
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: null })
    renderCustomer()
    await screen.findByText(/Confirme seu cadastro comercial/i)
    await fillPfForm(user)
    const dialog = await openReview(user)
    await user.click(within(dialog).getByRole('button', { name: 'Confirmar e salvar' }))

    expect(await screen.findByText(/Não encontramos um cadastro confirmado/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar confirmar novamente' }))

    expect(await screen.findByText('Documento inválido.')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Campo desconhecido.')
    expect(screen.queryByText('Confirmação pendente')).not.toBeInTheDocument()
    expect(screen.getByLabelText('CPF')).toHaveFocus()
  })
})

describe('CustomerData editing', () => {
  it('shows the server mask as text and PATCHes only changed editable fields', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    renderCustomer()

    expect(await screen.findByText('***.***.***-25')).toBeInTheDocument()
    expect(screen.queryByLabelText('CPF')).not.toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.getByText(/Correções devem ser solicitadas à administração/i)).toBeInTheDocument()

    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '(11) 3234-5678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    await waitFor(() => expect(updateClientProfile).toHaveBeenCalledTimes(1))
    expect(updateClientProfile).toHaveBeenCalledWith(
      { phone: '1132345678' },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(await screen.findByText('Dados atualizados.')).toBeInTheDocument()
  })

  it('retries an advisory readiness read without blocking the profile', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    fetchReadiness
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, ready: true, missing: [] })
    renderCustomer()

    expect(await screen.findByText(/Não foi possível verificar as pendências/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Tentar de novo' }))

    expect(await screen.findByText(/Dados para uma futura compra estão completos/i)).toBeInTheDocument()
    expect(
      screen.queryByText(/Checkout, frete e pagamento ainda não estão disponíveis/i),
    ).not.toBeInTheDocument()
    expect(screen.getByText('***.***.***-25')).toBeInTheDocument()
  })

  it('does not call PATCH when nothing changed', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    renderCustomer()
    await screen.findByText('***.***.***-25')

    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(updateClientProfile).not.toHaveBeenCalled()
    expect(screen.getByRole('status')).toHaveTextContent('Nenhuma alteração para salvar.')
  })

  it('reloads the persisted profile on an identity conflict', async () => {
    const user = userEvent.setup()
    const reloaded = { ...PROFILE, phone: '1132345678', updated_at: '2026-12-11T12:05:00+00:00' }
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: reloaded })
    updateClientProfile.mockResolvedValue({ kind: 'identity_locked', status: 409 })
    renderCustomer()
    await screen.findByText('***.***.***-25')
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '1132345678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByText(/A identidade deste cadastro foi alterada/i)).toBeInTheDocument()
    expect(fetchClientProfile).toHaveBeenCalledTimes(2)
    expect(screen.getByLabelText('Telefone com DDD')).toHaveValue('1132345678')
  })

  it('rereads the resource after an uncertain PATCH instead of claiming failure', async () => {
    const user = userEvent.setup()
    const persisted = { ...PROFILE, phone: '1132345678', updated_at: '2026-12-11T12:05:00+00:00' }
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: persisted })
    updateClientProfile.mockResolvedValue({ kind: 'timeout', status: 0 })
    renderCustomer()
    await screen.findByText('***.***.***-25')
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '1132345678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByText(/Não foi possível confirmar a resposta, mas o cadastro foi consultado/i))
      .toBeInTheDocument()
    expect(screen.getByText(/alteração está persistida/i)).toHaveClass('auth-alert--success')
    expect(screen.getByLabelText('Telefone com DDD')).toHaveValue('1132345678')
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeEnabled()
    expect(fetchClientProfile).toHaveBeenCalledTimes(2)
    expect(updateClientProfile).toHaveBeenCalledTimes(1)
  })

  it('syncs an unchanged readback and unlocks a later explicit edit', async () => {
    const user = userEvent.setup()
    const persisted = { ...PROFILE, phone: '1132345678', updated_at: '2026-12-11T12:05:00+00:00' }
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
    updateClientProfile
      .mockResolvedValueOnce({ kind: 'timeout', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: persisted })
    renderCustomer()
    await screen.findByText('***.***.***-25')
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '1132345678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByText(/A consulta foi concluída, mas a alteração enviada não aparece/i))
      .toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveClass('auth-alert--error')
    expect(screen.getByLabelText('Telefone com DDD')).toHaveValue('11912345678')
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeEnabled()
    expect(updateClientProfile).toHaveBeenCalledTimes(1)

    await user.clear(screen.getByLabelText('Telefone com DDD'))
    await user.type(screen.getByLabelText('Telefone com DDD'), '1132345678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    await waitFor(() => expect(updateClientProfile).toHaveBeenCalledTimes(2))
    expect(updateClientProfile).toHaveBeenLastCalledWith(
      { phone: '1132345678' },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
  })

  it('keeps verification pending when the recovery read fails, then unlocks after a later read', async () => {
    const user = userEvent.setup()
    fetchClientProfile
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({ kind: 'ok', status: 200, profile: PROFILE })
    updateClientProfile.mockResolvedValue({ kind: 'timeout', status: 0 })
    renderCustomer()
    await screen.findByText('***.***.***-25')
    const phone = screen.getByLabelText('Telefone com DDD')
    await user.clear(phone)
    await user.type(phone, '1132345678')
    await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

    expect(await screen.findByText(/Não foi possível verificar o estado do cadastro/i))
      .toBeInTheDocument()
    expect(screen.getByLabelText('Telefone com DDD')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeDisabled()
    expect(updateClientProfile).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Verificar estado' }))

    expect(await screen.findByText(/A consulta foi concluída, mas a alteração enviada não aparece/i))
      .toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveClass('auth-alert--error')
    expect(screen.getByLabelText('Telefone com DDD')).toHaveValue('11912345678')
    expect(screen.getByRole('button', { name: 'Salvar alterações' })).toBeEnabled()
    expect(updateClientProfile).toHaveBeenCalledTimes(1)
  })
})

describe('CustomerData session safety', () => {
  it('removes the previous account data when the session becomes anonymous', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    const view = renderCustomer()
    expect(await screen.findByText('***.***.***-25')).toBeInTheDocument()

    auth = { ...auth, status: 'anonymous', user: null }
    view.rerender(
      <MemoryRouter initialEntries={['/account/customer']}>
        <Routes>
          <Route path="/account/customer" element={<CustomerData />} />
          <Route path="/account/login" element={<p>Tela de entrar</p>} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByRole('link', { name: 'Entrar' })).toBeInTheDocument()
    expect(screen.queryByText('***.***.***-25')).not.toBeInTheDocument()
    expect(screen.queryByText('Ana Exemplo')).not.toBeInTheDocument()
  })

  it('ignores a delayed response from the previous account', async () => {
    let resolveFirst
    fetchClientProfile.mockReturnValueOnce(new Promise(done => { resolveFirst = done }))
    const view = renderCustomer()
    expect(await screen.findByText(/Carregando seus dados comerciais/i)).toBeInTheDocument()

    auth = {
      ...auth,
      user: { id: 2, email: 'bia@example.invalid', display_name: 'Bia' },
    }
    fetchClientProfile.mockResolvedValueOnce({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, id: 9, full_name: 'Bia', document_masked: '***.***.***-35' },
    })
    view.rerender(
      <MemoryRouter initialEntries={['/account/customer']}>
        <Routes>
          <Route path="/account/customer" element={<CustomerData />} />
          <Route path="/account/login" element={<p>Tela de entrar</p>} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText('***.***.***-35')).toBeInTheDocument()
    resolveFirst({ kind: 'ok', status: 200, profile: PROFILE })

    await waitFor(() => {
      expect(screen.queryByText('***.***.***-25')).not.toBeInTheDocument()
      expect(screen.queryByText('Ana Exemplo')).not.toBeInTheDocument()
    })
  })
})

describe('CustomerData embedded', () => {
  it('drops page chrome when embedded', async () => {
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    renderCustomer({ embedded: true })

    expect(await screen.findByRole('heading', { name: 'Dados para compra' })).toBeInTheDocument()
    expect(screen.queryByRole('main')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Voltar a Minha conta' })).not.toBeInTheDocument()
  })
})

describe('CustomerData global changes', () => {
  it('publishes a confirmed profile save without personal fields', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    updateClientProfile.mockResolvedValue({
      kind: 'ok',
      status: 200,
      profile: { ...PROFILE, phone: '1132345678' },
    })
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      renderCustomer()
      await screen.findByRole('heading', { name: 'Dados confirmados' })
      const phone = screen.getByLabelText('Telefone com DDD')
      await user.clear(phone)
      await user.type(phone, '(11) 3234-5678')
      await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

      await waitFor(() => expect(events).toContainEqual({
        kind: 'profile',
        id: null,
        uncertain: false,
      }))
      expect(Object.keys(events[0]).sort()).toEqual(['id', 'kind', 'uncertain'])
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })

  it('does not publish a confirmed profile change after a failed readback', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    updateClientProfile.mockResolvedValue({ kind: 'network', status: 0 })
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      renderCustomer()
      await screen.findByRole('heading', { name: 'Dados confirmados' })
      const phone = screen.getByLabelText('Telefone com DDD')
      await user.clear(phone)
      await user.type(phone, '(11) 3234-5678')
      await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

      await waitFor(() => expect(events.length).toBeGreaterThan(0))
      expect(events.every(event => event.uncertain === true)).toBe(true)
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })

  it('publishes profile uncertainty before the recovery read', async () => {
    const user = userEvent.setup()
    fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
    updateClientProfile.mockResolvedValue({ kind: 'network', status: 0 })
    const onWriteUncertain = vi.fn()
    const onSaved = vi.fn()
    const events = []
    const listener = event => events.push(event.detail)
    window.addEventListener(CLIENTS_CHANGED_EVENT, listener)
    try {
      render(
        <EditProfile
          profile={PROFILE}
          onSaved={onSaved}
          onReload={vi.fn()}
          onWriteUncertain={onWriteUncertain}
        />,
      )
      const phone = screen.getByLabelText('Telefone com DDD')
      await user.clear(phone)
      await user.type(phone, '(11) 3234-5678')
      await user.click(screen.getByRole('button', { name: 'Salvar alterações' }))

      await waitFor(() => expect(onWriteUncertain).toHaveBeenCalledTimes(1))
      expect(events).toContainEqual({
        kind: 'profile',
        id: null,
        uncertain: true,
      })
      expect(onSaved).toHaveBeenCalled()
    } finally {
      window.removeEventListener(CLIENTS_CHANGED_EVENT, listener)
    }
  })
})
