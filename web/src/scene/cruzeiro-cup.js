import referenceSrc from '../../../assets/copos/copo_cruzeiro.jpeg.jpeg'

// Dimensions follow the front orthographic reference; the interior stays open
// so the camera can travel above and behind the cup with the knife.
export function createCruzeiroCup(T, renderer) {
  const group = new T.Group()
  group.name = 'cruzeiro-cup'
  group.visible = false
  const blue = new T.MeshStandardMaterial({ color: 0x03132e, metalness: .12, roughness: .68 })
  const metal = new T.MeshStandardMaterial({ color: 0xc5cbd0, metalness: .9, roughness: .28 })
  const black = new T.MeshStandardMaterial({ color: 0x010203, roughness: .72 })
  const mesh = (geometry, material) => {
    const object = new T.Mesh(geometry, material)
    group.add(object)
    return object
  }
  const lathe = (points, material) => mesh(new T.LatheGeometry(points.map(([r, y]) => new T.Vector2(r, y)), 96), material)
  lathe([[0, -1.25], [.67, -1.25], [.73, -1.23], [.75, -1.17], [.75, -.98], [.7, -.86], [.68, -.78], [.64, 1.02]], blue)
  lathe([[.64, 1.02], [.64, 1.23], [.63, 1.25], [.59, 1.25], [.58, 1.22], [.58, -.95], [.54, -1.05], [0, -1.05]], metal)

  const handle = new T.Shape()
  handle.moveTo(-.63, .92)
  handle.lineTo(-1.03, .92)
  handle.quadraticCurveTo(-1.34, .92, -1.39, .59)
  handle.lineTo(-1.53, -.52)
  handle.quadraticCurveTo(-1.58, -.84, -1.28, -.94)
  handle.lineTo(-.69, -1.08)
  handle.lineTo(-.69, -.94)
  handle.lineTo(-1.24, -.81)
  handle.quadraticCurveTo(-1.43, -.76, -1.39, -.52)
  handle.lineTo(-1.25, .57)
  handle.quadraticCurveTo(-1.22, .78, -1.03, .78)
  handle.lineTo(-.63, .78)
  handle.closePath()
  const grip = mesh(new T.ExtrudeGeometry(handle, { depth: .14, bevelEnabled: true, bevelSegments: 3, steps: 1, bevelSize: .025, bevelThickness: .025, curveSegments: 16 }), black)
  grip.position.z = -.07

  // Isolate the silver engraving from the blue reference, without carrying
  // the reference grid or baked studio lighting onto the curved model.
  const engraving = new T.MeshStandardMaterial({ color: 0xd1d4cc, metalness: .65, roughness: .42, transparent: true, depthWrite: false })
  const badge = mesh(new T.CylinderGeometry(.65, .67, 1.12, 48, 1, true, -.5, 1), engraving)
  badge.position.y = .24
  badge.visible = false
  let disposed = false
  const source = new Image()
  source.onload = () => {
    if (disposed) return
    const canvas = document.createElement('canvas')
    canvas.width = 256; canvas.height = 448
    const context = canvas.getContext('2d')
    context.drawImage(source, 490, 355, 260, 445, 0, 0, 256, 448)
    const pixels = context.getImageData(0, 0, 256, 448)
    for (let i = 0; i < pixels.data.length; i += 4) {
      const red = pixels.data[i], green = pixels.data[i + 1], blue = pixels.data[i + 2]
      pixels.data[i + 3] = Math.round(Math.min(1, Math.max(0, (red - 90) / 65)) * Math.min(1, Math.max(0, 1 - (blue - green - 12) / 35)) * 255)
      pixels.data[i] = pixels.data[i + 1] = pixels.data[i + 2] = 255
    }
    context.putImageData(pixels, 0, 0)
    engraving.map = new T.CanvasTexture(canvas)
    engraving.map.anisotropy = renderer.capabilities.getMaxAnisotropy()
    engraving.needsUpdate = true
    badge.visible = true
  }
  source.src = referenceSrc
  return { group, dispose() { disposed = true; source.onload = null } }
}
