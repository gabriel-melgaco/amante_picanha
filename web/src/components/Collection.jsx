import { useEffect, useRef, useState } from 'react'
import { carouselPosition, wrapIndex } from '../lib/carousel.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import EditableText from './EditableText.jsx'
import ProductCard from './ProductCard.jsx'

const DRAG_START_PX = 7
const DRAG_STEP_PX = 40
const MAX_DRAG_PX = 150
const DRAG_SCALE = 0.65

/**
 * @param {{ slug: string, title: string, products: import('../data/mock-products.js').Product[], searchHit: { slug: string, productSlug?: string }|null }} props
 */
export default function Collection({
  slug,
  title,
  products,
  searchHit,
  content = DEFAULT_HOME_CONTENT,
  titleField = null,
}) {
  const total = products.length
  const carousel = total >= 2
  const [current, setCurrent] = useState(0)
  const sectionRef = useRef(null)
  const trackRef = useRef(null)
  /** @type {import('react').MutableRefObject<{ id: number, x: number, y: number, moved: boolean }|null>} */
  const dragRef = useRef(null)
  const suppressClickRef = useRef(false)
  const focusNextRef = useRef(false)

  useEffect(() => {
    setCurrent(value => Math.min(value, Math.max(total - 1, 0)))
  }, [total])

  useEffect(() => {
    if (!searchHit || searchHit.slug !== slug) return
    sectionRef.current?.scrollIntoView({ behavior: 'smooth' })
    if (!searchHit.productSlug) return
    const index = products.findIndex(p => p.slug === searchHit.productSlug)
    if (index >= 0) setCurrent(index)
  }, [searchHit, slug, products])

  useEffect(() => {
    if (!carousel) return

    function move(event) {
      const drag = dragRef.current
      const track = trackRef.current
      if (!drag || !track || event.pointerId !== drag.id) return
      const dx = event.clientX - drag.x
      if (!drag.moved) {
        if (Math.abs(dx) < DRAG_START_PX || Math.abs(dx) < Math.abs(event.clientY - drag.y)) return
        drag.moved = true
        track.classList.add('dragging')
      }
      const offset = Math.max(-MAX_DRAG_PX, Math.min(MAX_DRAG_PX, dx * DRAG_SCALE))
      track.style.setProperty('--drag-x', `${offset}px`)
    }

    function finishDrag(event) {
      const drag = dragRef.current
      if (!drag || event.pointerId !== drag.id) return
      const dx = event.clientX - drag.x
      suppressClickRef.current = drag.moved
      if (event.type === 'pointerup' && drag.moved && Math.abs(dx) > DRAG_STEP_PX) {
        setCurrent(value => wrapIndex(value + (dx < 0 ? 1 : -1), total))
      }
      dragRef.current = null
      trackRef.current?.classList.remove('dragging')
      trackRef.current?.style.removeProperty('--drag-x')
    }

    function cancelDrag() {
      const drag = dragRef.current
      if (!drag) return
      suppressClickRef.current = drag.moved
      dragRef.current = null
      trackRef.current?.classList.remove('dragging')
      trackRef.current?.style.removeProperty('--drag-x')
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', finishDrag)
    window.addEventListener('pointercancel', finishDrag)
    window.addEventListener('blur', cancelDrag)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', finishDrag)
      window.removeEventListener('pointercancel', finishDrag)
      window.removeEventListener('blur', cancelDrag)
    }
  }, [carousel, total])

  useEffect(() => {
    if (!focusNextRef.current) return
    focusNextRef.current = false
    trackRef.current?.children[current]?.querySelector('[data-product]')?.focus({ preventScroll: true })
  }, [current])

  function select(step) {
    setCurrent(value => wrapIndex(value + step, total))
  }

  function handleKeyDown(event) {
    if (!carousel || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return
    event.preventDefault()
    focusNextRef.current = Boolean(trackRef.current?.contains(document.activeElement))
    select(event.key === 'ArrowRight' ? 1 : -1)
  }

  function handlePointerDown(event) {
    if (!event.isPrimary || event.button !== 0) return
    suppressClickRef.current = false
    if (event.pointerType === 'mouse' && !event.target.closest('button')) event.preventDefault()
    dragRef.current = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false }
  }

  function handleClickCapture(event) {
    if (!suppressClickRef.current || !event.detail) return
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <section
      id={slug}
      ref={sectionRef}
      className={carousel ? `collection carousel${total >= 4 ? ' carousel--wide' : ''}` : 'collection'}
      aria-label={title}
      aria-roledescription={carousel ? 'carrossel' : undefined}
      onKeyDown={handleKeyDown}
    >
      <header>
        <h2>
          {titleField
            ? <EditableText field={titleField} value={title} />
            : title}
        </h2>
        <p>
          {products.some(product => product.listing)
            ? (
                <EditableText
                  field="collection_note"
                  value={content.collection_note}
                />
              )
            : 'Catálogo demonstrativo · Preços ilustrativos'}
        </p>
      </header>
      {carousel ? (
        <>
          <div className="carousel-stage">
            <div
              className="grid"
              ref={trackRef}
              onPointerDown={handlePointerDown}
              onDragStart={event => event.preventDefault()}
              onClickCapture={handleClickCapture}
            >
              {products.map((product, index) => {
                const position = carouselPosition(index, current, total)
                const selectable = position === 'left' || position === 'right' || position === 'left-far' || position === 'right-far'
                return (
                  <ProductCard
                    key={product.slug}
                    product={product}
                    position={position}
                    inert={position === 'back'}
                    collectionSlug={slug}
                    onSelect={selectable ? () => setCurrent(index) : undefined}
                  />
                )
              })}
            </div>
            <button type="button" className="carousel-edge" aria-label="Produto anterior" onClick={() => select(-1)}>‹</button>
            <button type="button" className="carousel-edge" aria-label="Próximo produto" onClick={() => select(1)}>›</button>
          </div>
          <div className="carousel-controls">
            <button type="button" aria-label="Produto anterior" onClick={() => select(-1)}>‹</button>
            <span role="status">{current + 1} de {total}</span>
            <button type="button" aria-label="Próximo produto" onClick={() => select(1)}>›</button>
          </div>
        </>
      ) : (
        <div className="grid">
          {products.map(product => (
            <ProductCard
              key={product.slug}
              product={product}
              collectionSlug={slug}
            />
          ))}
        </div>
      )}
    </section>
  )
}
