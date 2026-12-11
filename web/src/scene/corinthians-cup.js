import referenceSrc from '../../../assets/copos/copo_corinthians.jpeg'

export function createCorinthiansCup(T, renderer) {
  const group = new T.Group()
  group.name = 'corinthians-cup'
  group.visible = false
  const body = new T.MeshStandardMaterial({ color: 0x17191b, roughness: .72, metalness: .12, side: T.DoubleSide })
  const steel = new T.MeshStandardMaterial({ color: 0xbfc4c5, roughness: .28, metalness: .88 })
  const add = (geometry, material) => {
    const object = new T.Mesh(geometry, material)
    group.add(object)
    return object
  }
  const lathe = (points, material) => add(new T.LatheGeometry(points.map(([r, y]) => new T.Vector2(r, y)), 96), material)

  // The straight wall, rolled rim and weighted foot follow the orthographic
  // views. The inner metal surface remains visible from above.
  lathe([[.59, -1.01], [.62, -.94], [.65, 1.04]], body)
  lathe([[0, -1.28], [.55, -1.28], [.61, -1.25], [.62, -1.2], [.62, -1.01], [.59, -1.01]], steel)
  lathe([[.65, 1.04], [.67, 1.06], [.67, 1.28], [.64, 1.3], [.59, 1.3], [.58, 1.26], [.58, -.96], [.54, -1.04], [0, -1.04]], steel)

  const wrapMaterial = new T.MeshStandardMaterial({ color: 0xffffff, roughness: .7, metalness: .12 })
  const wrap = add(new T.CylinderGeometry(.657, .626, 2.03, 128, 1, true), wrapMaterial)
  wrap.position.y = .025
  // The visible front starts in the middle of the unwrapped 360° artwork.
  wrap.rotation.y = Math.PI
  wrap.visible = false

  let disposed = false
  const source = new Image()
  source.onload = () => {
    if (disposed) return
    const canvas = document.createElement('canvas')
    canvas.width = 2048; canvas.height = 768
    canvas.getContext('2d').drawImage(source, 545, 154, 1599, 586, 0, 0, canvas.width, canvas.height)
    const texture = new T.CanvasTexture(canvas)
    texture.encoding = T.sRGBEncoding
    texture.anisotropy = renderer.capabilities.getMaxAnisotropy()
    wrapMaterial.map = texture
    wrapMaterial.needsUpdate = true
    wrap.visible = true
  }
  source.src = referenceSrc
  return { group, dispose() { disposed = true; source.onload = null } }
}
