import { useHomeContentEditor } from '../lib/HomeContentEditorContext.jsx'

export default function EditableText({
  as: Tag = 'span',
  field,
  value,
  related = [],
  children,
  className,
  ...props
}) {
  const editor = useHomeContentEditor()
  const editable = Boolean(editor?.canEditReady)
  const content = children ?? value

  if (!editable) {
    return <Tag className={className} {...props}>{content}</Tag>
  }

  function open(event) {
    event.preventDefault()
    event.stopPropagation()
    editor.openEditor({
      field,
      related,
      anchor: event.currentTarget,
    })
  }

  function handleClickCapture(event) {
    event.preventDefault()
    event.stopPropagation()
  }

  function handleKeyDown(event) {
    if (event.key !== 'Enter' && event.key !== 'F2') return
    open(event)
  }

  return (
    <Tag
      {...props}
      className={className ? `home-editable ${className}` : 'home-editable'}
      data-home-edit-field={field}
      data-home-edit-related={related.length > 0 ? related.join(' ') : undefined}
      tabIndex={0}
      title="Duplo clique ou Enter para editar"
      onClickCapture={handleClickCapture}
      onDoubleClick={open}
      onKeyDown={handleKeyDown}
    >
      {content}
    </Tag>
  )
}
