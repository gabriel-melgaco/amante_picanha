export default function ImageGalleryField({
  id,
  label = 'Fotos',
  images = [],
  coverId = null,
  pendingFiles = [],
  disabled = false,
  busy = false,
  canUpload = true,
  uploadLabel = 'Enviar fotos',
  hint = '',
  onAddFiles,
  onRemovePending,
  onUpload,
  onRemoveImage,
  onSetCover,
}) {
  const locked = disabled || busy

  function fileName(item) {
    return item?.file?.name ?? item?.name ?? ''
  }

  return (
    <div className="image-gallery-field">
      <span className="product-image-field__label">{label}</span>
      {images.length === 0 ? (
        <p className="field-hint">Nenhuma foto na galeria.</p>
      ) : (
        <ul className="image-gallery-list" aria-label={`${label} salvas`}>
          {images.map(image => {
            const isCover = String(image.id) === String(coverId)
            return (
              <li key={image.id} className="image-gallery-item">
                <div className="image-gallery-thumb">
                  <img
                    src={image.url}
                    alt=""
                    width={image.width}
                    height={image.height}
                  />
                  {isCover && (
                    <span className="image-gallery-cover">Capa</span>
                  )}
                </div>
                <div className="account-actions">
                  {!isCover && (
                    <button
                      className="account-secondary"
                      type="button"
                      onClick={() => onSetCover?.(image.id)}
                      disabled={locked}
                    >
                      Definir capa
                    </button>
                  )}
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => onRemoveImage?.(image.id)}
                    disabled={locked}
                  >
                    Remover foto
                  </button>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {pendingFiles.length > 0 && (
        <ul className="image-gallery-pending" aria-label="Fotos selecionadas">
          {pendingFiles.map((item, index) => (
            <li key={`${fileName(item)}-${index}`}>
              <span>{fileName(item)}</span>
              <button
                className="account-secondary"
                type="button"
                onClick={() => onRemovePending?.(index)}
                disabled={locked}
              >
                Remover selecionada
              </button>
            </li>
          ))}
        </ul>
      )}

      <label htmlFor={id}>Adicionar fotos</label>
      <input
        id={id}
        type="file"
        multiple
        accept="image/jpeg,image/png,image/webp"
        onChange={event => {
          const selected = Array.from(event.target.files ?? [])
          event.target.value = ''
          if (selected.length > 0) onAddFiles?.(selected)
        }}
        disabled={locked}
      />
      {canUpload && (
        <div className="account-actions">
          <button
            className="account-secondary"
            type="button"
            onClick={() => onUpload?.()}
            disabled={locked || pendingFiles.length === 0}
          >
            {busy ? 'Enviando…' : uploadLabel}
          </button>
        </div>
      )}
      {hint && <p className="field-hint">{hint}</p>}
    </div>
  )
}
