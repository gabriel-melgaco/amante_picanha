import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import ProductImageField from './ProductImageField.jsx'

vi.mock('../api/managementProducts.js', () => ({
  newOperationId: vi.fn(),
}))

import { newOperationId } from '../api/managementProducts.js'

const uploadedImage = {
  id: 1,
  url: '/api/management/products/1/image/?v=1',
  width: 10,
  height: 10,
  content_type: 'image/png',
  byte_size: 100,
  created_at: '2026-12-13T12:00:00+00:00',
}

beforeEach(() => {
  vi.clearAllMocks()
  newOperationId.mockReturnValueOnce('operation-1').mockReturnValue('operation-2')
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
