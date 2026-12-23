import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import KnifeScene from './KnifeScene.jsx'

vi.mock('../scene/knife-scene.js', () => ({
  initKnifeScene: () => ({ selectModel: async () => true, dispose: () => {} }),
}))

afterEach(() => vi.useRealTimers())

it('changes teams every 10 seconds, resets after manual choice, and can pause', async () => {
  vi.useFakeTimers()
  render(<KnifeScene />)
  await act(async () => vi.advanceTimersByTime(0))

  await act(async () => vi.advanceTimersByTime(10000))
  expect(document.getElementById('gl')).toHaveClass('model-leaving')
  await act(async () => vi.advanceTimersByTime(320))
  expect(document.getElementById('gl')).toHaveClass('model-entering')
  await act(async () => vi.advanceTimersByTime(420))
  expect(screen.getByRole('button', { name: 'Corinthians' })).toHaveAttribute('aria-pressed', 'true')

  fireEvent.click(screen.getByRole('button', { name: 'Palmeiras' }))
  expect(document.getElementById('gl')).toHaveClass('model-leaving')
  await act(async () => vi.advanceTimersByTime(320))
  expect(document.getElementById('gl')).toHaveClass('model-entering')
  await act(async () => vi.advanceTimersByTime(420))
  expect(document.getElementById('gl')).not.toHaveClass('model-entering')
  await act(async () => vi.advanceTimersByTime(9999))
  expect(screen.getByRole('button', { name: 'Palmeiras' })).toHaveAttribute('aria-pressed', 'true')

  await act(async () => vi.advanceTimersByTime(1))
  await act(async () => vi.advanceTimersByTime(320))
  await act(async () => vi.advanceTimersByTime(420))
  expect(screen.getByRole('button', { name: 'São Paulo' })).toHaveAttribute('aria-pressed', 'true')

  fireEvent.click(screen.getByRole('button', { name: 'Pausar troca automática dos times' }))
  await act(async () => vi.advanceTimersByTime(10000))
  expect(screen.getByRole('button', { name: 'São Paulo' })).toHaveAttribute('aria-pressed', 'true')
  fireEvent.click(screen.getByRole('button', { name: 'Retomar troca automática dos times' }))
  await act(async () => vi.advanceTimersByTime(10000))
  await act(async () => vi.advanceTimersByTime(320))
  await act(async () => vi.advanceTimersByTime(420))
  expect(screen.getByRole('button', { name: 'Botafogo' })).toHaveAttribute('aria-pressed', 'true')
})
