// 球面 Albers 等积圆锥投影，中央经线 105°，标准纬线 25°、47°。
const rad = Math.PI / 180
const south = 25 * rad, north = 47 * rad
const n = (Math.sin(south) + Math.sin(north)) / 2
const c = Math.cos(south) ** 2 + 2 * n * Math.sin(south)

export function projectNational([longitude, latitude]) {
  const angle = n * (longitude - 105) * rad
  const radius = 6371 * Math.sqrt(c - 2 * n * Math.sin(latitude * rad)) / n
  return [radius * Math.sin(angle), -radius * Math.cos(angle)]
}

// 海南岛和东海线段留在主图，南部岛礁和断续线在右下附图中按原位绘制。
export function projectGeometry({ type, coordinates }, code) {
  const polygon = rings => rings.map(ring => ring.map(projectNational))
  if (type === 'Polygon') return { type, coordinates: polygon(coordinates) }
  const southEdge = code === '460000' ? 18 : code === '100000_JD' ? 22 : null
  const rings = southEdge === null ? coordinates
    : coordinates.filter(p => p[0].some(([, lat]) => lat >= southEdge))
  return { type, coordinates: rings.map(polygon) }
}
