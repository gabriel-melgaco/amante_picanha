export function createTeamCup(T, renderer, team) {
  const group = new T.Group()
  group.name = `${team.id}-cup`
  group.visible = false
  const body = new T.MeshStandardMaterial({ color: team.cupBodyColor, roughness: team.id === 'cruzeiro' ? .7 : .72, metalness: .12, side: T.DoubleSide })
  const steel = new T.MeshStandardMaterial({ color: team.id === 'cruzeiro' ? 0xc5cbd0 : 0xbfc4c5, roughness: .28, metalness: .88 })
  const wrapMaterial = new T.MeshStandardMaterial({ color: 0xffffff, roughness: .7, metalness: .12 })
  const add = (geometry, material) => {
    const object = new T.Mesh(geometry, material)
    group.add(object)
    return object
  }
  const lathe = (points, material) => add(new T.LatheGeometry(points.map(([r, y]) => new T.Vector2(r, y)), 96), material)

  // Tapered open cup with a metal foot, inner wall and rolled rim.
  lathe([[.48, -1.01], [.74, 1.04]], body)
  lathe([[0, -1.28], [.42, -1.28], [.47, -1.25], [.48, -1.2], [.48, -1.01]], steel)
  lathe([[.74, 1.04], [.76, 1.06], [.76, 1.28], [.73, 1.3], [.68, 1.3], [.67, 1.26], [.42, -.96], [.38, -1.04], [0, -1.04]], steel)

  const wrap = add(new T.CylinderGeometry(.746, .486, 2.05, 128, 1, true), wrapMaterial)
  wrap.position.y = .015
  wrap.rotation.y = Math.PI
  wrap.visible = false

  let disposed = false
  const source = new Image()
  source.onload = () => {
    if (disposed) return
    const canvas = document.createElement('canvas')
    canvas.width = 2048; canvas.height = 768
    canvas.getContext('2d').drawImage(source, ...team.cupCrop, 0, 0, canvas.width, canvas.height)
    const texture = new T.CanvasTexture(canvas)
    texture.encoding = T.sRGBEncoding
    texture.anisotropy = renderer.capabilities.getMaxAnisotropy()
    wrapMaterial.map = texture
    wrapMaterial.needsUpdate = true
    wrap.visible = true
  }
  source.src = team.cupSrc

  return { group, dispose() {
    disposed = true
    source.onload = null
    wrapMaterial.map?.dispose()
    for (const object of group.children) object.geometry.dispose()
    body.dispose()
    steel.dispose()
    wrapMaterial.dispose()
  } }
}
