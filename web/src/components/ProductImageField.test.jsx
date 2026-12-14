import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ProductImageField from './ProductImageField.jsx'

vi.mock('../api/managementProducts.js', () => ({
  newOperationId: vi.fn(),
}))

import { newOperationId } from '../api/managementProducts.js'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolveFn, rejectFn) => {
    resolve = resolveFn
    reject = rejectFn
  })
  return { promise, resolve, reject }
}

const uploadedImage = {
  id: 1,
  operation_id: 'operation-1',
  url: '/api/management/products/1/image/?v=1',
  width: 10,
  height: 10,
  content_type: 'image/png',
  byte_size: 100,
  created_at: '2026-12-13T12:00:00+00:00',
}

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  newOperationId.mockReturnValueOnce('operation-1').mockReturnValue('operation-2')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

it('keeps the original operation and file while an upload is uncertain', async () => {
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-uncertain-test"
      onUpload={onUpload}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  const other = new File(['other'], 'other.png', { type: 'image/png' })
  const input = screen.getByLabelText('Escolher arquivo')
  await user.upload(input, original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/Não foi possível confirmar o envio/),
  ).toBeInTheDocument()
  expect(input).toBeDisabled()

  fireEvent.change(input, { target: { files: [other] } })
  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))

  expect(onUpload).toHaveBeenNthCalledWith(1, original, 'operation-1')
  expect(onUpload).toHaveBeenNthCalledWith(2, original, 'operation-1')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
})

it('does not upload without a recovery identity', async () => {
  const onUpload = vi.fn()
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      onUpload={onUpload}
    />,
  )

  await user.upload(
    screen.getByLabelText('Escolher arquivo'),
    new File(['x'], 'x.png', { type: 'image/png' }),
  )
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/Não foi possível salvar o recibo de recuperação/),
  ).toBeInTheDocument()
  expect(onUpload).not.toHaveBeenCalled()
})

it('does not upload when the recovery marker cannot be persisted', async () => {
  const area = {
    getItem: vi.fn(() => null),
    setItem: vi.fn(() => { throw new Error('quota exceeded') }),
    removeItem: vi.fn(),
  }
  vi.stubGlobal('sessionStorage', area)
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-preflight-test"
      onUpload={onUpload}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  await user.upload(screen.getByLabelText('Escolher arquivo'), original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/Não foi possível salvar o recibo de recuperação/),
  ).toBeInTheDocument()
  expect(onUpload).not.toHaveBeenCalled()
  expect(screen.getByText('original.png')).toBeInTheDocument()

  vi.unstubAllGlobals()
  sessionStorage.clear()
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(onUpload).toHaveBeenCalledTimes(1)
  expect(onUpload).toHaveBeenCalledWith(original, 'operation-1')
  expect(
    await screen.findByText(/Não foi possível confirmar o envio/),
  ).toBeInTheDocument()
  expect(
    JSON.parse(sessionStorage.getItem('image-preflight-test')),
  ).toMatchObject({ operationId: 'operation-1', fileName: 'original.png' })
})

it('keeps an uncertain operation when storage fails on the retry', async () => {
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-retry-storage-test"
      onUpload={onUpload}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  await user.upload(screen.getByLabelText('Escolher arquivo'), original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  await screen.findByText(/Não foi possível confirmar o envio/)

  vi.stubGlobal('sessionStorage', {
    getItem: vi.fn(() => null),
    setItem: vi.fn(() => { throw new Error('quota exceeded') }),
    removeItem: vi.fn(),
  })
  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))

  expect(
    await screen.findByText(/Não foi possível salvar o recibo de recuperação/),
  ).toBeInTheDocument()
  expect(onUpload).toHaveBeenCalledTimes(1)
  expect(
    screen.getByRole('button', { name: 'Verificar envio' }),
  ).toBeInTheDocument()

  vi.unstubAllGlobals()
  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))

  expect(onUpload).toHaveBeenCalledTimes(2)
  expect(onUpload).toHaveBeenNthCalledWith(2, original, 'operation-1')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
  expect(sessionStorage.getItem('image-retry-storage-test')).toBeNull()
})

it('keeps the marker when a confirmed upload cannot be cleaned up', async () => {
  const data = new Map()
  const area = {
    getItem: vi.fn(key => (data.has(key) ? data.get(key) : null)),
    setItem: vi.fn((key, value) => { data.set(key, String(value)) }),
    removeItem: vi.fn(() => { throw new Error('denied') }),
  }
  vi.stubGlobal('sessionStorage', area)
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-clear-test"
      onUpload={onUpload}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  await user.upload(screen.getByLabelText('Escolher arquivo'), original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/marcador local de recuperação não pôde ser removido/i),
  ).toBeInTheDocument()
  expect(onUpload).toHaveBeenCalledTimes(1)
  expect(
    screen.getByRole('button', { name: 'Verificar envio' }),
  ).toBeInTheDocument()
  expect(data.has('image-clear-test')).toBe(true)

  vi.unstubAllGlobals()
  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))

  expect(onUpload).toHaveBeenCalledTimes(2)
  expect(onUpload).toHaveBeenNthCalledWith(2, original, 'operation-1')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
  expect(sessionStorage.getItem('image-clear-test')).toBeNull()
})

it('treats an unconfirmable positive response as uncertain and preserves the operation', async () => {
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'invalid_response', status: 200 })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-recovery-test"
      onUpload={onUpload}
      onRefresh={vi.fn()}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  await user.upload(screen.getByLabelText('Escolher arquivo'), original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/Não foi possível confirmar o envio/),
  ).toBeInTheDocument()
  expect(screen.getByLabelText('Escolher arquivo')).toBeDisabled()
  expect(screen.queryByText('Imagem enviada.')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))
  expect(onUpload).toHaveBeenNthCalledWith(1, original, 'operation-1')
  expect(onUpload).toHaveBeenNthCalledWith(2, original, 'operation-1')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
})

it('keeps the original operation when a verification retry is rejected', async () => {
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
    .mockResolvedValueOnce({ kind: 'storage_unavailable', status: 503 })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-retry-test"
      onUpload={onUpload}
    />,
  )

  const original = new File(['original'], 'original.png', {
    type: 'image/png',
  })
  await user.upload(screen.getByLabelText('Escolher arquivo'), original)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  await screen.findByText(/Não foi possível confirmar o envio/)

  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))
  expect(
    await screen.findByText(/armazenamento de imagens está indisponível/i),
  ).toBeInTheDocument()
  expect(
    screen.getByRole('button', { name: 'Verificar envio' }),
  ).toBeInTheDocument()
  expect(screen.queryByText('Imagem enviada.')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Verificar envio' }))
  expect(onUpload).toHaveBeenNthCalledWith(2, original, 'operation-1')
  expect(onUpload).toHaveBeenNthCalledWith(3, original, 'operation-1')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
})

it('does not release a new upload while the state refresh is pending or failed', async () => {
  const refresh = deferred()
  const onRefresh = vi.fn(() => refresh.promise)
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-refresh-test"
      onUpload={onUpload}
      onRefresh={onRefresh}
    />,
  )

  await user.upload(
    screen.getByLabelText('Escolher arquivo'),
    new File(['x'], 'x.png', { type: 'image/png' }),
  )
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  await screen.findByText(/Não foi possível confirmar o envio/)
  expect(
    screen.getByRole('button', { name: 'Iniciar novo envio' }),
  ).toBeDisabled()

  await user.click(screen.getByRole('button', { name: 'Consultar estado' }))
  expect(
    screen.getByRole('button', { name: 'Iniciar novo envio' }),
  ).toBeDisabled()
  expect(screen.queryByText(/Envio confirmado/)).not.toBeInTheDocument()

  refresh.resolve({ kind: 'server', status: 500 })
  await waitFor(() => {
    expect(
      screen.getByRole('button', { name: 'Iniciar novo envio' }),
    ).toBeDisabled()
  })
  expect(screen.queryByText(/Envio confirmado/)).not.toBeInTheDocument()
})

it('restores an uncertain image marker after remount without pretending the file exists', async () => {
  const onUpload = vi.fn().mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
  const onRefresh = vi.fn()
  const user = userEvent.setup()
  const view = render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-reload-test"
      onUpload={onUpload}
      onRefresh={onRefresh}
    />,
  )

  await user.upload(
    screen.getByLabelText('Escolher arquivo'),
    new File(['x'], 'x.png', { type: 'image/png' }),
  )
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  await screen.findByText(/Não foi possível confirmar o envio/)
  view.unmount()

  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-reload-test"
      onUpload={vi.fn()}
      onRefresh={onRefresh}
    />,
  )

  expect(
    screen.getByText(/arquivo original não está mais disponível/i),
  ).toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'Verificar envio' }),
  ).not.toBeInTheDocument()
  expect(
    screen.getByRole('button', { name: 'Iniciar novo envio' }),
  ).toBeDisabled()
  expect(onUpload).toHaveBeenCalledTimes(1)
})

it('confirms an operation only when the refreshed image carries its operation id', async () => {
  const onUpload = vi.fn().mockResolvedValueOnce({ kind: 'uncertain', status: 0 })
  const onRefresh = vi.fn().mockResolvedValue({
    kind: 'ok',
    image: uploadedImage,
  })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-confirm-test"
      onUpload={onUpload}
      onRefresh={onRefresh}
    />,
  )

  await user.upload(
    screen.getByLabelText('Escolher arquivo'),
    new File(['x'], 'x.png', { type: 'image/png' }),
  )
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  await screen.findByText(/Não foi possível confirmar o envio/)
  await user.click(screen.getByRole('button', { name: 'Consultar estado' }))

  expect(await screen.findByText(/Envio confirmado/)).toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'Iniciar novo envio' }),
  ).not.toBeInTheDocument()
})

it('starts a new upload operation only after explicit confirmation', async () => {
  const onUpload = vi
    .fn()
    .mockResolvedValueOnce({ kind: 'operation_conflict', status: 409 })
    .mockResolvedValueOnce({ kind: 'ok', image: uploadedImage })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-new-operation-test"
      onUpload={onUpload}
    />,
  )

  const first = new File(['first'], 'first.png', { type: 'image/png' })
  const second = new File(['second'], 'second.png', { type: 'image/png' })
  await user.upload(screen.getByLabelText('Escolher arquivo'), first)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  expect(
    await screen.findByText(/já foi usada com outra imagem/i),
  ).toBeInTheDocument()
  expect(onUpload).toHaveBeenCalledTimes(1)

  await user.click(screen.getByRole('button', { name: 'Iniciar novo envio' }))
  expect(onUpload).toHaveBeenCalledTimes(1)
  await user.click(screen.getByRole('button', { name: 'Confirmar novo envio' }))
  expect(screen.getByLabelText('Escolher arquivo')).not.toBeDisabled()

  await user.upload(screen.getByLabelText('Escolher arquivo'), second)
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))
  expect(onUpload).toHaveBeenNthCalledWith(2, second, 'operation-2')
  expect(await screen.findByText('Imagem enviada.')).toBeInTheDocument()
})

it('does not claim success when the server reports a replaced operation', async () => {
  const onUpload = vi.fn().mockResolvedValue({
    kind: 'image_replaced',
    status: 409,
  })
  const user = userEvent.setup()
  render(
    <ProductImageField
      id="product-image"
      label="Imagem do produto"
      image={null}
      recoveryKey="image-replaced-test"
      onUpload={onUpload}
    />,
  )

  await user.upload(
    screen.getByLabelText('Escolher arquivo'),
    new File(['x'], 'x.png', { type: 'image/png' }),
  )
  await user.click(screen.getByRole('button', { name: 'Enviar imagem' }))

  expect(
    await screen.findByText(/substituída por outra imagem/i),
  ).toBeInTheDocument()
  expect(screen.queryByText('Imagem enviada.')).not.toBeInTheDocument()
})
