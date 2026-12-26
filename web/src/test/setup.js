import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

if (typeof window !== 'undefined') {
  window.scrollTo = () => {}
}

if (!globalThis.IntersectionObserver) {
  globalThis.IntersectionObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

if (
  globalThis.HTMLDialogElement
  && typeof globalThis.HTMLDialogElement.prototype.showModal !== 'function'
) {
  globalThis.HTMLDialogElement.prototype.showModal = function showModal() {
    this.open = true
  }
  globalThis.HTMLDialogElement.prototype.close = function close() {
    this.open = false
    this.dispatchEvent(new Event('close'))
  }
}

afterEach(() => cleanup())
